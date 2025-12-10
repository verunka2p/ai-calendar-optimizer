import datetime
import os.path
import json
import re

import google.generativeai as genai
from dotenv import load_dotenv

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

from flask import Flask, jsonify, render_template, request

load_dotenv()

# This restores the hidden files from Render's Environment Variables
def restore_file_from_env(env_var, file_name):
    content = os.getenv(env_var)
    if content:
        with open(file_name, 'w') as f:
            f.write(content)
            print(f"Restored {file_name} from environment variable.")

# Restore the keys before the app tries to use them
restore_file_from_env('GOOGLE_CREDENTIALS_JSON', 'credentials.json')
restore_file_from_env('GOOGLE_TOKEN_JSON', 'token.json')

# --- AI Setup ---
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY")
if not GEMINI_API_KEY:
    raise ValueError("GEMINI_API_KEY not found. Did you create a .env file?")

genai.configure(api_key=GEMINI_API_KEY)
model = genai.GenerativeModel(model_name="gemini-2.5-flash-preview-09-2025")

# --- Google Calendar Setup ---
SCOPES = ['https://www.googleapis.com/auth/calendar']
TOKEN_PATH = 'token.json'
CREDS_PATH = 'credentials.json'

def get_calendar_service():
    """Authenticates and returns a Google Calendar service object."""
    creds = None
    if os.path.exists(TOKEN_PATH):
        creds = Credentials.from_authorized_user_file(TOKEN_PATH, SCOPES)
    
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            print("Refreshing expired credentials...")
            creds.refresh(Request())
        else:
            print("No valid credentials found, starting auth flow...")
            flow = InstalledAppFlow.from_client_secrets_file(CREDS_PATH, SCOPES)
            creds = flow.run_local_server(port=0)
        
        with open(TOKEN_PATH, 'w') as token:
            token.write(creds.to_json())
            print(f"Credentials saved to {TOKEN_PATH}")
            
    return build('calendar', 'v3', credentials=creds)

def get_this_weeks_events():
    """Fetches all events for the current week (Sun-Sat)."""
    service = get_calendar_service()

    today = datetime.date.today()
    days_past_sunday = (today.weekday() + 1) % 7
    start_of_week = today - datetime.timedelta(days=days_past_sunday)
    end_of_week = start_of_week + datetime.timedelta(days=6)
    
    timeMin = datetime.datetime.combine(start_of_week, datetime.time.min).isoformat() + 'Z'
    timeMax = datetime.datetime.combine(end_of_week, datetime.time.max).isoformat() + 'Z'

    print(f"Fetching events from {start_of_week} to {end_of_week}...")
    
    events_result = service.events().list(
        calendarId='primary', 
        timeMin=timeMin,
        timeMax=timeMax,
        singleEvents=True,
        orderBy='startTime'
    ).execute()
    
    return events_result.get('items', [])

app = Flask(__name__)

@app.route('/')
def home():
    return render_template('index.html')

@app.route('/get_events')
def get_events_route():
    try:
        events = get_this_weeks_events()
        return jsonify(events)
    except Exception as e:
        return jsonify({"error": str(e)}), 500

@app.route('/analyze_week', methods=['POST'])
def analyze_week_route():
    print("...Request received at /analyze_week endpoint...")
    try:
        data = request.get_json()
        user_focus = data.get('focus', '')

        events = get_this_weeks_events()
        # Even if no events found, we still want to analyze the empty week
        if not events:
            events = [] 

        event_list_for_ai = []
        for event in events:
            event_summary = event.get('summary', 'No Title')
            start = event['start'].get('dateTime', event['start'].get('date'))
            event_list_for_ai.append(f"- {event_summary} (Starts: {start})")
        
        # --- PROMPT: FOCUS ON READABLE STRINGS ---
        prompt_text = f"""
        You are a smart productivity assistant.
        
        MY SCHEDULE:
        {'\n'.join(event_list_for_ai)}

        MY GOAL:
        "{user_focus if user_focus else "General time optimization"}"

        Based on this, return a JSON object with:
        1. "summary": 2-3 sentences about my week.
        2. "suggestions": A list of 3 specific strings.
        
        CRITICAL RULES:
        - Dates MUST be human readable (e.g., "Monday at 10 AM", "Tuesday at 2 PM").
        - Do NOT use vague terms like "Morning" or "Afternoon". Give specific start times.
        - Output ONLY valid JSON.
        
        Example Format:
        {{
          "summary": "You are busy on Monday.",
          "suggestions": ["Tuesday at 2:00 PM: Study for exam", "Wednesday at 5:30 PM: Gym session", "Friday at 9:00 AM: Review notes"]
        }}
        """
        
        print("Sending prompt to Gemini AI...")
        response = model.generate_content(prompt_text)
        
        print("\n--- RAW AI RESPONSE ---")
        print(response.text)
        print("-----------------------\n")
        
        # Clean the response just in case
        match = re.search(r'\{[\s\S]*\}', response.text)
        
        if match:
            json_str = match.group(0)
            ai_json = json.loads(json_str)
            return jsonify(ai_json)
        else:
            raise ValueError("Could not find JSON brackets in response.")

    except Exception as e:
        print(f'An error occurred: {e}')
        return jsonify({"error": str(e)}), 500

if __name__ == '__main__':
    app.run(debug=True)