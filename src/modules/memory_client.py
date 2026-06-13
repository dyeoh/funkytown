"""
Daisy-Mem Structured Memory Integration
=========================================

Binds to Funkytown's event_bus to capture high-level milestones (logins, rune
solves, deaths, disconnects, channel swaps) and pushes them as persistent
memories directly into the daisy-mem server.
"""

import socket
import urllib.request
import json
import threading
import time
from src.common.events import event_bus


class DaisyMemClient:
    """Event-driven client for the central daisy-mem memory server."""

    def __init__(self, project_id="funkytown"):
        self.project_id = project_id
        # Detect host IP or local fallback
        self.base_urls = [
            "http://127.0.0.1:9200/save",
            "http://10.0.100.1:9200/save"
        ]
        self.active_url = None
        self.computer_name = socket.gethostname()

    def start(self):
        """Subscribe to the global event bus."""
        event_bus.subscribe(self._on_event)
        print(f"[DaisyMem] Subscribed to EventBus. VM: '{self.computer_name}'")

    def save_memory(self, content: str, m_type: str = "discovery", tags: list = None):
        """Push a memory asynchronously in a background thread."""
        threading.Thread(
            target=self._save_memory_sync,
            args=(content, m_type, tags),
            daemon=True
        ).start()

    def _save_memory_sync(self, content: str, m_type: str, tags: list):
        # Enrich tags with context
        enriched_tags = [self.project_id, self.computer_name.lower()]
        if tags:
            enriched_tags.extend(tags)

        payload = {
            "content": content,
            "type": m_type,
            "project_id": self.project_id,
            "tags": enriched_tags
        }
        data = json.dumps(payload).encode("utf-8")

        # Try active URL first
        urls_to_try = [self.active_url] if self.active_url else self.base_urls
        for url in urls_to_try:
            if not url:
                continue
            try:
                req = urllib.request.Request(
                    url,
                    data=data,
                    headers={"Content-Type": "application/json"},
                    method="POST"
                )
                with urllib.request.urlopen(req, timeout=2) as res:
                    if res.status == 200:
                        self.active_url = url
                        return True
            except Exception:
                pass

        # Fallback to verify other URLs if active failed
        if self.active_url:
            self.active_url = None
            for url in self.base_urls:
                try:
                    req = urllib.request.Request(
                        url,
                        data=data,
                        headers={"Content-Type": "application/json"},
                        method="POST"
                    )
                    with urllib.request.urlopen(req, timeout=2) as res:
                        if res.status == 200:
                            self.active_url = url
                            return True
                except Exception:
                    pass
        return False

    def _on_event(self, event: dict):
        """Map EventBus logs to Daisy-Mem structures."""
        event_type = event.get('type')
        data = event.get('data', {})
        severity = event.get('severity', 'info')

        content = None
        m_type = "discovery"
        tags = []

        if event_type == 'state_change':
            old_s = data.get('old', 'Unknown')
            new_s = data.get('new', 'Unknown')
            # Only record major switches to keep memory lean
            if new_s in ('Enabled', 'Idle'):
                content = f"Bot state transitioned from '{old_s}' to '{new_s}' on VM '{self.computer_name}'."
                tags = ["state_change", new_s.lower()]

        elif event_type == 'death':
            content = f"ALERT: Character death detected on VM '{self.computer_name}'! Activating safety/respawn flow."
            m_type = "bugfix"
            tags = ["death", "alert"]

        elif event_type == 'disconnect':
            content = f"ALERT: Connection lost! Disconnected dialog detected on VM '{self.computer_name}'."
            m_type = "bugfix"
            tags = ["disconnect", "alert"]

        elif event_type == 'rune_detected':
            pos = data.get('pos', [0.0, 0.0])
            content = f"Elite Rune detected on screen at relative coordinates {pos} on VM '{self.computer_name}'."
            tags = ["rune", "detected"]

        elif event_type == 'rune_solve_start':
            pos = data.get('pos', [0.0, 0.0])
            content = f"Initiated local Rune Solver sequence at coordinates {pos} on VM '{self.computer_name}'."
            tags = ["rune", "solve_start"]

        elif event_type == 'rune_solve_end':
            content = f"Rune Solver sequence finished successfully on VM '{self.computer_name}'."
            tags = ["rune", "solve_success"]

        elif event_type == 'channel_change':
            reason = data.get('reason', 'manual')
            content = f"Triggered automatic channel change (Reason: {reason}) on VM '{self.computer_name}' to avoid detection."
            tags = ["channel_change", reason]

        elif event_type == 'max_meso':
            content = f"Active character reached daily Meso Limit on VM '{self.computer_name}'. Triggering scheduled character rotation."
            tags = ["max_meso", "character_swap"]

        elif event_type == 'swap_error':
            err = data.get('error', 'Unknown')
            content = f"ERROR: Failed to complete character swap on VM '{self.computer_name}': {err}."
            m_type = "bugfix"
            tags = ["swap_error", "error"]

        elif event_type == 'black_screen':
            content = f"ALERT: Unresponsive black screen detected on VM '{self.computer_name}'. Attempting recovery."
            m_type = "bugfix"
            tags = ["black_screen", "alert"]

        # Push to daisy-mem if we mapped it
        if content:
            self.save_memory(content, m_type, tags)


# Global instance
memory_client = DaisyMemClient()
