"""
Click Verification via ROI Pixel Change Detection
===================================================

Verifies that a mouse click caused a visual change in the game UI
by comparing a region of interest (ROI) around the click position
before and after the click.

Uses cursor-excluded Mean Absolute Difference (MAD) with consecutive-
frame debounce to eliminate false positives from cursor glow and
transient animation flickers.

Usage:
    from src.common.click_verify import verify_click_change, verified_interception_click

    # Low-level: capture before frame yourself, then verify after click
    changed = verify_click_change(frame_pos)

    # High-level: move → click → verify → retry (all-in-one)
    success = verified_interception_click(screen_pos, clicks=2, max_wait=3.0)
"""

import time

import cv2
import numpy as np

from src.common import config


# ---------------------------------------------------------------------------
# Tunable Parameters
# ---------------------------------------------------------------------------

# Side length of square ROI around click (pixels).
# Game UI slots are ~40-50px; 80px captures slot + surrounding context.
DEFAULT_ROI_SIZE = 80

# Radius of circular cursor exclusion zone (pixels).
# Game cursor is ~24px wide; 12px radius covers hotspot + glow.
DEFAULT_CURSOR_RADIUS = 12

# MAD threshold for "changed" (0-255 grayscale scale).
# Noise floor ~1-3, subtle highlight ~5-8, item appear/disappear ~15-40.
DEFAULT_MAD_THRESHOLD = 6.0

# Max seconds to poll for visual change after click.
# Server-sided actions typically respond within 0.3-1.5s.
DEFAULT_MAX_WAIT = 2.0

# Seconds between frame polls.
# At 15 FPS idle, frame interval = 67ms. 80ms ensures at least one new frame.
DEFAULT_POLL_INTERVAL = 0.08

# Consecutive changed frames required for confirmation.
# Eliminates single-frame glitches. Adds worst-case ~80ms.
DEFAULT_CONFIRM_FRAMES = 2

# Delay after moving cursor before capturing "before" snapshot.
# Ensures the cursor has settled and the frame reflects the pre-click state.
SETTLE_DELAY = 0.05

# Delay between retries when click verification fails.
RETRY_DELAY = 0.3


# ---------------------------------------------------------------------------
# Core Verification
# ---------------------------------------------------------------------------

def _extract_roi(frame, x, y, roi_size):
    """Extract ROI bounds, clamped to frame edges."""
    half = roi_size // 2
    h, w = frame.shape[:2]
    y1 = max(0, y - half)
    y2 = min(h, y + half)
    x1 = max(0, x - half)
    x2 = min(w, x + half)
    return y1, y2, x1, x2


def _create_cursor_mask(roi_h, roi_w, cx, cy, radius):
    """
    Create boolean mask excluding a circular cursor area.
    True = include pixel, False = exclude (cursor zone).
    """
    mask = np.ones((roi_h, roi_w), dtype=bool)
    yy, xx = np.ogrid[:roi_h, :roi_w]
    mask[(xx - cx) ** 2 + (yy - cy) ** 2 <= radius ** 2] = False
    return mask


def verify_click_change(click_pos_frame, roi_size=DEFAULT_ROI_SIZE,
                        cursor_radius=DEFAULT_CURSOR_RADIUS,
                        threshold=DEFAULT_MAD_THRESHOLD,
                        max_wait=DEFAULT_MAX_WAIT,
                        poll_interval=DEFAULT_POLL_INTERVAL,
                        confirm_frames=DEFAULT_CONFIRM_FRAMES):
    """
    Verify that a click caused a visual change in the surrounding ROI.

    Captures a "before" snapshot of the ROI, then polls the frame buffer
    for a persistent change (debounced with confirm_frames). The cursor
    hotspot is masked out to prevent false positives from cursor glow.

    :param click_pos_frame: (x, y) position in frame coordinates
    :param roi_size:        Side length of square ROI around click
    :param cursor_radius:   Radius of cursor exclusion zone
    :param threshold:       MAD threshold for "changed" (0-255 scale)
    :param max_wait:        Max seconds to poll for change
    :param poll_interval:   Seconds between frame polls
    :param confirm_frames:  Consecutive changed frames required
    :return: True if a persistent visual change was detected
    """
    frame_before = config.capture.frame
    if frame_before is None:
        return False

    x, y = int(click_pos_frame[0]), int(click_pos_frame[1])
    y1, y2, x1, x2 = _extract_roi(frame_before, x, y, roi_size)

    roi_h, roi_w = y2 - y1, x2 - x1
    if roi_h < 4 or roi_w < 4:
        return False

    # Create cursor exclusion mask (one-time cost per call)
    cx, cy = x - x1, y - y1
    mask = _create_cursor_mask(roi_h, roi_w, cx, cy, cursor_radius)

    # Capture "before" grayscale ROI
    roi_before = cv2.cvtColor(
        frame_before[y1:y2, x1:x2], cv2.COLOR_BGR2GRAY
    ).astype(np.int16)

    consecutive = 0
    start = time.time()
    last_frame_id = id(frame_before)

    while time.time() - start < max_wait:
        time.sleep(poll_interval)

        frame_after = config.capture.frame
        if frame_after is None:
            continue

        # Skip if same frame object (not yet updated by capture thread)
        current_id = id(frame_after)
        if current_id == last_frame_id:
            continue
        last_frame_id = current_id

        roi_after = cv2.cvtColor(
            frame_after[y1:y2, x1:x2], cv2.COLOR_BGR2GRAY
        ).astype(np.int16)

        # Masked Mean Absolute Difference
        diff = np.abs(roi_after - roi_before)
        masked_diff = diff[mask]
        if masked_diff.size == 0:
            continue

        mad = float(np.mean(masked_diff))
        if mad > threshold:
            consecutive += 1
            if consecutive >= confirm_frames:
                return True
        else:
            consecutive = 0

    return False


# ---------------------------------------------------------------------------
# High-Level Verified Click
# ---------------------------------------------------------------------------

def _to_frame_pos(screen_pos):
    """Convert screen-absolute position to frame-relative position."""
    window = config.capture.window
    return (
        screen_pos[0] - window['left'],
        screen_pos[1] - window['top'],
    )


def verified_interception_click(screen_pos, button='left', clicks=1,
                                max_attempts=3, move_delay=0.6,
                                max_wait=DEFAULT_MAX_WAIT,
                                roi_size=DEFAULT_ROI_SIZE,
                                threshold=DEFAULT_MAD_THRESHOLD,
                                confirm_frames=DEFAULT_CONFIRM_FRAMES,
                                label=""):
    """
    Move cursor to screen_pos, click, and verify visual change.
    Retries up to max_attempts if no change is detected.

    Replaces the fire-and-forget pattern:
        interception.move_to(x, y)
        time.sleep(delay)
        interception.left_click(n)
        time.sleep(server_delay)

    With a verified loop that exits early on success or retries on failure.

    :param screen_pos:     (x, y) absolute screen position
    :param button:         'left' or 'right'
    :param clicks:         Number of clicks (1 for single, 2 for double)
    :param max_attempts:   Maximum click retry attempts
    :param move_delay:     Delay after moving cursor before clicking
    :param max_wait:       Max seconds to poll for visual change per attempt
    :param roi_size:       ROI size for change detection
    :param threshold:      MAD threshold for change detection
    :param confirm_frames: Consecutive changed frames required
    :param label:          Optional label for log messages
    :return: True if click verified, False if all attempts failed
    """
    import interception

    frame_pos = _to_frame_pos(screen_pos)
    prefix = f"[ClickVerify] {label} " if label else "[ClickVerify] "

    interception.move_to(screen_pos[0], screen_pos[1])
    time.sleep(move_delay)

    for attempt in range(max_attempts):
        # Settle frame after cursor movement
        time.sleep(SETTLE_DELAY)

        # Perform click
        if button == 'left':
            interception.left_click(clicks)
        else:
            interception.right_click(clicks)

        # Verify visual change
        if verify_click_change(
            frame_pos,
            roi_size=roi_size,
            threshold=threshold,
            max_wait=max_wait,
            confirm_frames=confirm_frames,
        ):
            return True

        # Log retry
        if attempt < max_attempts - 1:
            print(f"{prefix}Click not registered, retry {attempt + 1}/{max_attempts}")
            time.sleep(RETRY_DELAY)

    print(f"{prefix}Click verification failed after {max_attempts} attempts")
    return False
