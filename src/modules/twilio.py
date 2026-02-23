"""SMS notification via Twilio. Settings read from local_settings."""

from twilio.rest import Client
from twilio.base.exceptions import TwilioRestException

from src.common.local_settings import local_settings

# Read notification config from local settings
_notif = local_settings.get_notification_config()
fromNumber = _notif.get('twilio_from_number', '')
toNumber = _notif.get('twilio_to_number', '')
charName = _notif.get('char_name', '')

account_sid = _notif.get('twilio_account_sid', '') or '123'
auth_token = _notif.get('twilio_auth_token', '') or '123'
sms_enabled = _notif.get('sms_enabled', False)

# Only create client if SMS is enabled
client = Client(account_sid, auth_token) if sms_enabled else None

def notify_number(message):
    if(client):
        try:
            sms_message = client.messages.create(
                from_=fromNumber,
                body="{}: {}".format(charName, message),
                to=toNumber
            )
            print(f"SMS sent successfully. SID: {sms_message.sid}")
        except TwilioRestException as e:
            print(f"Twilio error: {e.msg} (Error code: {e.code})")
        except Exception as e:
            print(f"Failed to send SMS: {str(e)}")
