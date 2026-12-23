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

# Default to your specific calendar ID from env, fallback to 'primary'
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

@mcp.tool()
def list_upcoming_events(max_results: int = 10) -> str:
    """List upcoming events from the target Google Calendar."""
    service = get_calendar_service()
    target_id = DEFAULT_CALENDAR_ID
    now = datetime.datetime.now(datetime.timezone.utc).isoformat()

    events_result = (
        service.events()
        .list(
            calendarId=target_id,
            timeMin=now,
            maxResults=max_results,
            singleEvents=True,
            orderBy="startTime",
        )
        .execute()
    )
    events = events_result.get("items", [])

    if not events:
        return f"No upcoming events found in calendar: {target_id}"

    output = []
    for event in events:
        start = event["start"].get("dateTime", event["start"].get("date"))
        output.append(f"- {start}: {event.get('summary', '(No Title)')}")
    return "\n".join(output)


@mcp.tool()
def create_event(
    summary: str,
    start_time: str,
    end_time: str,
    description: str = "",
) -> str:
    """
    Create an event in the target Google Calendar.
    start_time and end_time must be in ISO 8601 format (e.g. '2026-12-25T10:00:00+01:00').
    """
    service = get_calendar_service()
    target_id = DEFAULT_CALENDAR_ID

    event_body = {
        "summary": summary,
        "description": description,
        "start": {"dateTime": start_time},
        "end": {"dateTime": end_time},
    }

    created = (
        service.events()
        .insert(calendarId=target_id, body=event_body)
        .execute()
    )
    return f"Event created: {created.get('htmlLink')}"


if __name__ == "__main__":
    mcp.run()