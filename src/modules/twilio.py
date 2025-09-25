import os
from twilio.rest import Client
from twilio.base.exceptions import TwilioRestException

from dotenv import load_dotenv

load_dotenv()

#Twilio Messaging settings
fromNumber = os.getenv("TWILIO_FROM_NUMBER", "")
toNumber = os.getenv("TWILIO_TO_NUMBER", "")
charName = os.getenv("CHAR_NAME", "")

account_sid = os.getenv("TWILIO_ACCOUNT_SID", "123")
auth_token = os.getenv("TWILIO_AUTH_TOKEN", "123")
sms_enabled = os.getenv("SMS_ENABLED", "false").lower() == "true"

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
            # Optional: Log the error or take alternative action
            # You could also try to send again after a delay, or disable SMS temporarily