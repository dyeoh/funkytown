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


def _create_cursor_mask(roi_h, roi_w, cursor_positions, radius):
    """
    Create boolean mask excluding circular cursor areas.
    Supports multiple positions to handle cursor being at different
    locations in the before vs after frames.

    :param roi_h:            Height of ROI
    :param roi_w:            Width of ROI
    :param cursor_positions: List of (cx, cy) positions relative to ROI to exclude
    :param radius:           Radius of exclusion zone per position
    :return: Boolean mask (True = include, False = exclude)
    """
    mask = np.ones((roi_h, roi_w), dtype=bool)
    yy, xx = np.ogrid[:roi_h, :roi_w]
    for cx, cy in cursor_positions:
        mask[(xx - cx) ** 2 + (yy - cy) ** 2 <= radius ** 2] = False
    return mask


def verify_click_change(click_pos_frame, roi_size=DEFAULT_ROI_SIZE,
                        cursor_radius=DEFAULT_CURSOR_RADIUS,
                        threshold=DEFAULT_MAD_THRESHOLD,
                        max_wait=DEFAULT_MAX_WAIT,
                        poll_interval=DEFAULT_POLL_INTERVAL,
                        confirm_frames=DEFAULT_CONFIRM_FRAMES,
                        frame_before=None,
                        cursor_pos_before=None):
    """
    Verify that a click caused a visual change in the surrounding ROI.

    Polls the frame buffer for a persistent change compared to the
    "before" snapshot (debounced with confirm_frames). Cursor hotspots
    are masked out to prevent false positives from cursor glow.

    Both the click position and the prior cursor position (if different)
    are excluded from the comparison, so cursor movement into or out of
    the ROI never triggers a false positive.

    :param click_pos_frame:   (x, y) click position in frame coordinates
    :param roi_size:          Side length of square ROI around click
    :param cursor_radius:     Radius of cursor exclusion zone
    :param threshold:         MAD threshold for "changed" (0-255 scale)
    :param max_wait:          Max seconds to poll for change
    :param poll_interval:     Seconds between frame polls
    :param confirm_frames:    Consecutive changed frames required
    :param frame_before:      Pre-click frame to compare against.
                              If None, captures from live buffer (less reliable).
    :param cursor_pos_before: (x, y) cursor position in frame coords BEFORE
                              the move. If provided, that area is also masked
                              to avoid false positives from cursor departure.
    :return: True if a persistent visual change was detected
    """
    if frame_before is None:
        frame_before = config.capture.frame
    if frame_before is None:
        return False

    x, y = int(click_pos_frame[0]), int(click_pos_frame[1])
    y1, y2, x1, x2 = _extract_roi(frame_before, x, y, roi_size)

    roi_h, roi_w = y2 - y1, x2 - x1
    if roi_h < 4 or roi_w < 4:
        return False

    # Immediately crop the ROI from the full frame and convert to grayscale.
    # This releases the reference to the full frame so only the small
    # region around the click is kept in memory.
    roi_before = cv2.cvtColor(
        frame_before[y1:y2, x1:x2].copy(), cv2.COLOR_BGR2GRAY
    ).astype(np.int16)
    before_frame_id = id(frame_before)
    del frame_before  # Release full frame — only roi_before is needed

    # Build list of cursor positions to exclude from comparison.
    # Always exclude the click position (cursor is there after move_to).
    cursor_positions = [(x - x1, y - y1)]

    # If the cursor was somewhere else before, also exclude that spot —
    # the cursor departing from its old position changes pixels too.
    if cursor_pos_before is not None:
        prev_x, prev_y = int(cursor_pos_before[0]), int(cursor_pos_before[1])
        prev_cx, prev_cy = prev_x - x1, prev_y - y1
        # Only exclude if the old position falls within the ROI
        if 0 <= prev_cx < roi_w and 0 <= prev_cy < roi_h:
            cursor_positions.append((prev_cx, prev_cy))

    mask = _create_cursor_mask(roi_h, roi_w, cursor_positions, cursor_radius)

    consecutive = 0
    start = time.time()
    last_frame_id = before_frame_id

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

        # Only extract the small ROI around the click — not the full frame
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


def _get_cursor_frame_pos():
    """
    Get the current cursor position in frame coordinates.
    Returns None if the cursor is outside the game window.
    """
    try:
        import win32api
        sx, sy = win32api.GetCursorPos()
    except Exception:
        return None

    window = config.capture.window
    fx = sx - window['left']
    fy = sy - window['top']

    # Only return if cursor is within the game window frame
    if 0 <= fx < window['width'] and 0 <= fy < window['height']:
        return (fx, fy)
    return None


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

    Captures a "before" frame while the cursor is still at its previous
    position, then moves the cursor, clicks, and polls for change.
    Both the old and new cursor positions are masked out to prevent
    false positives from cursor movement.

    On retries, the cursor is re-moved to the target position in case
    it drifted, and a fresh "before" frame is captured.

    Uses vkeys wrappers for mouse input so the win32 fallback is used
    automatically on Hyper-V VMs where Interception mouse doesn't work.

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
    from src.common.vkeys import mouse_move_to, mouse_left_click, mouse_right_click

    frame_pos = _to_frame_pos(screen_pos)
    prefix = f"[ClickVerify] {label} " if label else "[ClickVerify] "

    for attempt in range(max_attempts):
        # Capture "before" frame while cursor is at its current position
        # (before we move it to the click target). This gives us a clean
        # baseline without the cursor contaminating the target ROI.
        cursor_before_frame = _get_cursor_frame_pos()
        time.sleep(SETTLE_DELAY)
        frame_before = config.capture.frame

        # Move cursor to click target
        mouse_move_to(screen_pos[0], screen_pos[1])
        time.sleep(move_delay)

        # Perform click
        if button == 'left':
            mouse_left_click(clicks)
        else:
            mouse_right_click(clicks)

        # Verify visual change, passing the pre-move frame and old cursor pos
        if verify_click_change(
            frame_pos,
            roi_size=roi_size,
            threshold=threshold,
            max_wait=max_wait,
            confirm_frames=confirm_frames,
            frame_before=frame_before,
            cursor_pos_before=cursor_before_frame,
        ):
            return True

        # Log retry
        if attempt < max_attempts - 1:
            print(f"{prefix}Click not registered, retry {attempt + 1}/{max_attempts}")
            time.sleep(RETRY_DELAY)

    print(f"{prefix}Click verification failed after {max_attempts} attempts")
    return False
