"""Lightweight audio playback for alert sounds, used by Notifier."""

import array
import threading
import time

import miniaudio


class AudioPlayer:
    """Lightweight audio player using miniaudio (replaces pygame.mixer).

    Supports load/play/stop/volume for MP3/WAV/OGG alert sounds.
    Uses miniaudio's background playback thread — no SDL dependency.
    """

    def __init__(self):
        self._device = None
        self._volume = 0.5
        self._current_file = None
        self._lock = threading.Lock()

    def load(self, path):
        """Load an audio file for playback."""
        self.stop()
        self._current_file = path

    def set_volume(self, volume):
        """Set playback volume (0.0 to 1.0)."""
        self._volume = max(0.0, min(1.0, volume))

    def play(self, loops=0):
        """Play the loaded audio file.

        Args:
            loops: -1 for infinite loop, 0 for single play.
        """
        if not self._current_file:
            return
        self.stop()

        path = self._current_file
        volume = self._volume
        loop = loops == -1

        def _playback():
            with self._lock:
                try:
                    decoded = miniaudio.decode_file(path)
                    samples = decoded.samples
                    # Apply volume scaling
                    if volume < 1.0:
                        samples = array.array(samples.typecode,
                                              (int(s * volume) for s in samples))

                    while True:
                        stream = miniaudio.stream_raw_pcm_memory(
                            samples, decoded.nchannels,
                            miniaudio.width_from_format(decoded.sample_format)
                        )
                        device = miniaudio.PlaybackDevice(
                            output_format=decoded.sample_format,
                            nchannels=decoded.nchannels,
                            sample_rate=decoded.sample_rate
                        )
                        self._device = device
                        device.start(stream)

                        # Wait for playback to finish or stop() to be called
                        while device.running:
                            time.sleep(0.05)

                        device.close()
                        self._device = None

                        if not loop:
                            break
                except Exception:
                    pass

        thread = threading.Thread(target=_playback, daemon=True)
        thread.start()

    def stop(self):
        """Stop current playback."""
        device = self._device
        if device is not None:
            try:
                device.stop()
                device.close()
            except Exception:
                pass
            self._device = None
