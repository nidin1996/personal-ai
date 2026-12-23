import datetime
import os
import keyring
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from mcp.server.mcpserver import MCPServer

# Read/write scope for Google Calendar
SCOPES = ["https://www.googleapis.com/auth/calendar"]

# Default to your specific calendar ID from env
DEFAULT_CALENDAR_ID = keyring.get_password("GoogleCalender", "default")
CREDENTIALS_FILE = os.environ.get("GOOGLE_CREDENTIALS_PATH", "credentials.json")
TOKEN_FILE = os.environ.get("GOOGLE_TOKEN_PATH", "token.json")

mcp = MCPServer("Google Calendar MCP")


def get_calendar_service():
    """Authenticates and returns the Google Calendar API service."""
    creds = None
    if os.path.exists(TOKEN_FILE):
        creds = Credentials.from_authorized_user_file(TOKEN_FILE, SCOPES)

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            flow = InstalledAppFlow.from_client_secrets_file(
                CREDENTIALS_FILE, SCOPES
            )
            creds = flow.run_local_server(port=0)
        with open(TOKEN_FILE, "w") as token:
            token.write(creds.to_json())

    return build("calendar", "v3", credentials=creds)
