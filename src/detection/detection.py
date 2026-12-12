"""A module for classifying directional arrows using TensorFlow."""

import cv2
import numpy as np
import tensorflow as tf

from src.common import utils
from src.common.bot_state import BotState

#############################
#       Constants           #
#############################
# HSV range for filtering rune arrow colors (orange through green)
_ARROW_HSV_LOWER = (1, 100, 100)
_ARROW_HSV_UPPER = (75, 255, 255)

# Canny edge detection thresholds
_CANNY_LOW = 200
_CANNY_HIGH = 300

# Crop region for isolating rune area from full frame
_RUNE_CROP_TOP = 120            # Pixels from top to skip HUD
_RUNE_CROP_BOTTOM_FRAC = 0.5   # Use top half of frame
_RUNE_CROP_LEFT_FRAC = 0.25    # Skip left quarter
_RUNE_CROP_RIGHT_FRAC = 0.75   # Skip right quarter

# Padding dimensions for rune box preprocessing (model input size)
_RUNE_PAD_HEIGHT = 384
_RUNE_PAD_WIDTH = 455

_MODEL_DIR = 'assets/models/rune_model_rnn_filtered_cannied/saved_model'


#########################
#       Functions       #
#########################
def load_model():
    """
    Loads the saved model's weights into a TensorFlow model.
    :return:    The TensorFlow model object.
    """
    return tf.saved_model.load(_MODEL_DIR)


def canny(image):
    """
    Performs Canny edge detection on IMAGE and converts to BGR for model input.
    :param image:   The input image as a Numpy array.
    :return:        The edges in IMAGE as a 3-channel BGR array.
    """
    image = cv2.Canny(image, _CANNY_LOW, _CANNY_HIGH)
    colored = cv2.cvtColor(image, cv2.COLOR_GRAY2BGR)
    return colored


def filter_color(image):
    """
    Filters out all colors outside the rune arrow HSV range,
    eliminating noise around the arrows.
    :param image:   The input image.
    :return:        The color-filtered image.
    """
    hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, _ARROW_HSV_LOWER, _ARROW_HSV_UPPER)
    return cv2.bitwise_and(image, image, mask=mask)


def run_inference_for_single_image(model, image):
    """
    Performs an inference once.
    :param model:   The model object to use.
    :param image:   The input image.
    :return:        The model's predictions including bounding boxes and classes.
    """

    image = np.asarray(image)

    input_tensor = tf.convert_to_tensor(image)
    input_tensor = input_tensor[tf.newaxis,...]

    model_fn = model.signatures['serving_default']
    output_dict = model_fn(input_tensor)

    num_detections = int(output_dict.pop('num_detections'))
    output_dict = {key: value[0,:num_detections].numpy()
                   for key, value in output_dict.items()}
    output_dict['num_detections'] = num_detections
    output_dict['detection_classes'] = output_dict['detection_classes'].astype(np.int64)
    return output_dict


MIN_CONFIDENCE = 0.5
MAX_DETECTIONS = 4


def sort_by_confidence(model, image):
    """
    Runs a single inference on the image and returns the best four classifications.
    :param model:   The model object to use.
    :param image:   The input image.
    :return:        The model's top four predictions.
    """

    output_dict = run_inference_for_single_image(model, image)
    zipped = list(zip(output_dict['detection_scores'],
                      output_dict['detection_boxes'],
                      output_dict['detection_classes'],
                      strict=True))
    pruned = [t for t in zipped if t[0] > MIN_CONFIDENCE]
    pruned.sort(key=lambda x: x[0], reverse=True)
    return pruned[:MAX_DETECTIONS]


def get_boxes(model, image):
    """
    Returns the bounding boxes of the top four classified arrows.
    :param model:   The model object to predict with.
    :param image:   The input image.
    :return:        Up to four bounding boxes.
    """

    return [t[1:] for t in sort_by_confidence(model, image)]


@utils.run_if_enabled
def merge_detection(model, image):
    """
    Run two inferences: one on the upright image, and one on the image rotated 90 degrees.
    Only considers vertical arrows and merges the results of the two inferences together.
    (Vertical arrows in the rotated image are actually horizontal arrows).
    :param model:   The model object to use.
    :param image:   The input image.
    :return:        A list of four arrow directions.
    """

    label_map = {1: 'up', 2: 'down', 3: 'left', 4: 'right'}
    converter = {'up': 'right', 'down': 'left'}         # For the 'rotated inferences'
    classes = []

    # Preprocessing: crop to rune region, filter colors, detect edges
    height, width, channels = image.shape
    cropped = image[
        _RUNE_CROP_TOP:int(height * _RUNE_CROP_BOTTOM_FRAC),
        int(width * _RUNE_CROP_LEFT_FRAC):int(width * _RUNE_CROP_RIGHT_FRAC)
    ]
    filtered = filter_color(cropped)
    cannied = canny(filtered)

    # Isolate the rune box
    height, width, channels = cannied.shape
    boxes = get_boxes(model, cannied)
    if len(boxes) == MAX_DETECTIONS:
        y_mins = [b[0][0] for b in boxes]
        x_mins = [b[0][1] for b in boxes]
        y_maxes = [b[0][2] for b in boxes]
        x_maxes = [b[0][3] for b in boxes]
        left = int(round(min(x_mins) * width))
        right = int(round(max(x_maxes) * width))
        top = int(round(min(y_mins) * height))
        bottom = int(round(max(y_maxes) * height))
        rune_box = cannied[top:bottom, left:right]

        # Pad the rune box with black borders, effectively eliminating the noise around it
        height, width, channels = rune_box.shape
        preprocessed = np.full((_RUNE_PAD_HEIGHT, _RUNE_PAD_WIDTH, channels), (0, 0, 0), dtype=np.uint8)
        x_offset = (_RUNE_PAD_WIDTH - width) // 2
        y_offset = (_RUNE_PAD_HEIGHT - height) // 2

        if x_offset > 0 and y_offset > 0:
            preprocessed[y_offset:y_offset+height, x_offset:x_offset+width] = rune_box

        # Run detection on preprocessed image
        lst = sort_by_confidence(model, preprocessed)
        lst.sort(key=lambda x: x[1][1])
        classes = [label_map[item[2]] for item in lst]

        # Run detection on rotated image
        rotated = cv2.rotate(preprocessed, cv2.ROTATE_90_COUNTERCLOCKWISE)
        lst = sort_by_confidence(model, rotated)
        lst.sort(key=lambda x: x[1][2], reverse=True)
        rotated_classes = [converter[label_map[item[2]]]
                           for item in lst
                           if item[2] in [1, 2]]

        # Merge the two detection results
        for i in range(len(classes)):
            if rotated_classes and classes[i] in ['left', 'right']:
                classes[i] = rotated_classes.pop(0)
    return classes


# Script for testing the detection module by itself
if __name__ == '__main__':
    # Dev check of the rune-arrow model on the live game, captured the same way
    # the bot does (WGC window capture; the other backends were removed).
    from src.common import config
    from src.login.launcher_screen import launcher_screen
    from src.modules.capture import Capture
    config.state_manager.set_state(BotState.ENABLED)
    model = load_model()
    handle = launcher_screen.find_client_window()
    capture = Capture()
    if handle is None or not capture._ensure_camera(handle):  # noqa: SLF001 - dev script
        raise SystemExit('MapleStory window not found / capture failed')
    while True:
        frame = capture.screenshot()
        if frame is not None:
            cv2.imshow('frame', canny(filter_color(frame)))
            arrows = merge_detection(model, frame)
            print(arrows)
        if cv2.waitKey(1) & 0xFF == 27:     # 27 is ASCII for the Esc key
            break
    capture._release_camera()  # noqa: SLF001 - dev script
