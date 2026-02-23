import os
import json
import pandas as pd
import requests
from datetime import datetime, timedelta
from dotenv import load_dotenv
from google.oauth2 import service_account
from googleapiclient.discovery import build
from models import db, KPIKey, ReportData
from flask import Flask

load_dotenv()

def get_google_sheets_service():
    service_account_info = json.loads(os.getenv('GOOGLE_SERVICE_ACCOUNT_JSON'))
    credentials = service_account.Credentials.from_service_account_info(service_account_info)
    service = build('sheets', 'v4', credentials=credentials)
    return service

def fetch_kpi_keys():
    spreadsheet_id = os.getenv('KPI_SPREADSHEET_ID')
    service = get_google_sheets_service()
    range_name = 'kpi_key!A:I'  # report_id,report_name,source_table,main_report_name,category_name,id,parent_category_id,kpi_mini,kpi_selected
    
    result = service.spreadsheets().values().get(spreadsheetId=spreadsheet_id, range=range_name).execute()
    values = result.get('values', [])
    
    if not values:
        print('No data found in Google Sheets.')
        return []
    
    headers = values[0]
    data = [dict(zip(headers, row)) for row in values[1:]]
    return data

def process_hospcode(code):
    # Handle ="32045" format
    if isinstance(code, str) and code.startswith('="') and code.endswith('"'):
        return code[2:-1]
    return str(code)

def load_health_office():
    df = pd.read_csv('health_office.csv', low_memory=False)
    # Replace long hospital name with short version
    df['ชื่อ'] = df['ชื่อ'].str.replace('โรงพยาบาลส่งเสริมสุขภาพตำบล', 'รพ.สต.', regex=False)
    # Column mapping: hospcode = "รหัส 5 หลัก", hos_name = "ชื่อ"
    df['hospcode'] = df['รหัส 5 หลัก'].apply(process_hospcode)
    return dict(zip(df['hospcode'], df['ชื่อ']))

def is_data_obsolete(data_list):
    """Check if the latest record in the data is more than a year old."""
    if not data_list:
        return False
    
    # Common date fields in MOPH API
    date_fields = ['d_update', 'date_update', 'last_update', 'd_serv']
    
    latest_date = None
    for item in data_list:
        for field in date_fields:
            val = item.get(field)
            if val:
                try:
                    # Try common formats
                    dt = None
                    if '-' in val:
                        dt = datetime.strptime(val[:10], '%Y-%m-%d')
                    elif '/' in val:
                        dt = datetime.strptime(val[:10], '%d/%m/%Y')
                    
                    if dt and (latest_date is None or dt > latest_date):
                        latest_date = dt
                except:
                    continue
    
    if latest_date:
        one_year_ago = datetime.now() - timedelta(days=365)
        return latest_date < one_year_ago
    return False

# Global session for connection reuse
_moph_session = None
_moph_consecutive_errors = 0
_moph_session_reset_threshold = 10  # Reset session after this many consecutive errors

# Header variants for rotation
_header_variants = [
    {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
        'Accept': 'application/json, text/plain, */*',
        'Accept-Language': 'en-US,en;q=0.9,th;q=0.8',
        'Accept-Encoding': 'gzip, deflate, br',
        'Connection': 'keep-alive',
        'Cache-Control': 'no-cache',
        'Referer': 'https://opendata.moph.go.th/',
        'Origin': 'https://opendata.moph.go.th',
        'Sec-Fetch-Dest': 'empty',
        'Sec-Fetch-Mode': 'cors',
        'Sec-Fetch-Site': 'same-origin',
        'DNT': '1'
    },
    {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36',
        'Accept': 'application/json, text/plain, */*',
        'Accept-Language': 'en-US,en;q=0.9,th;q=0.8',
        'Accept-Encoding': 'gzip, deflate, br',
        'Connection': 'close',  # Different connection setting
        'Cache-Control': 'max-age=0',
        'Referer': 'https://opendata.moph.go.th/',
        'Origin': 'https://opendata.moph.go.th',
        'Sec-Fetch-Dest': 'empty',
        'Sec-Fetch-Mode': 'cors',
        'Sec-Fetch-Site': 'same-origin',
        'Upgrade-Insecure-Requests': '1'
    },
    {
        'User-Agent': 'Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
        'Accept': 'application/json, text/plain, */*',
        'Accept-Language': 'en-US,en;q=0.9,th;q=0.8',
        'Accept-Encoding': 'gzip, deflate, br',
        'Connection': 'keep-alive',
        'Cache-Control': 'no-cache',
        'Referer': 'https://opendata.moph.go.th/',
        'Origin': 'https://opendata.moph.go.th',
        'Sec-Fetch-Dest': 'empty',
        'Sec-Fetch-Mode': 'cors',
        'Sec-Fetch-Site': 'same-origin',
        'DNT': '1',
        'X-Forwarded-For': '203.150.1.1'  # Simulate different IP
    }
]

_current_header_variant = 0

def reset_moph_session():
    """Reset the global MOPH session to clear state"""
    global _moph_session, _moph_consecutive_errors, _current_header_variant
    if _moph_session:
        try:
            _moph_session.close()
        except:
            pass
        _moph_session = None
    _moph_consecutive_errors = 0
    # Rotate to next header variant
    _current_header_variant = (_current_header_variant + 1) % len(_header_variants)
    print(f"  🔄 MOPH session reset - clearing connection state, using header variant {_current_header_variant + 1}")

def get_moph_session():
    """Get or create MOPH session with proper configuration"""
    global _moph_session, _current_header_variant
    if _moph_session is None:
        _moph_session = requests.Session()
        # Configure session with current header variant
        _moph_session.headers.update(_header_variants[_current_header_variant])
        # Set reasonable timeouts
        _moph_session.timeout = 30
        print(f"  🆕 Created new MOPH session with header variant {_current_header_variant + 1}")
    return _moph_session

def fetch_moph_data(source_table, year='2569', max_retries=3, force_fresh_session=False):
    """Fetch data from MOPH API with retry logic, session management, and better error handling"""
    global _moph_consecutive_errors
    
    url = f"https://opendata.moph.go.th/api/report_data/{source_table}/{year}"
    
    # Show URL being fetched
    print(f"  📡 Fetching: {url}")
    
    # Reset session if forced or if we've had too many consecutive errors
    if force_fresh_session or _moph_consecutive_errors >= _moph_session_reset_threshold:
        reset_moph_session()
    
    # Get session (will create new one if reset)
    session = get_moph_session()
    
    for attempt in range(max_retries):
        try:
            print(f"  🔍 Attempt {attempt + 1}/{max_retries}")
            print(f"  📋 Session state: {len(session.cookies)} cookies, {_moph_consecutive_errors} consecutive errors")
            
            response = session.get(url, timeout=30)
            
            # Log response details
            print(f"  📊 Response status: {response.status_code}")
            print(f"  ⏱️  Response time: {response.elapsed.total_seconds():.2f}s")
            print(f"  🔤 Content-Type: {response.headers.get('content-type', 'unknown')}")
            print(f"  📏 Content-Length: {response.headers.get('content-length', 'unknown')}")
            print(f"  🔑 Server: {response.headers.get('server', 'unknown')}")
            
            if response.status_code == 200:
                # Success! Reset consecutive error counter
                _moph_consecutive_errors = 0
                
                try:
                    data = response.json()
                    print(f"  ✅ Response received, data type: {type(data)}")
                    print(f"  📦 Response size: {len(response.text)} characters")
                    
                    if isinstance(data, list):
                        print(f"  Successfully fetched {len(data)} records for {source_table}")
                        return data
                    elif isinstance(data, dict) and 'data' in data and isinstance(data['data'], list):
                        # Handle nested data structure
                        nested_data = data['data']
                        print(f"  Successfully fetched {len(nested_data)} records from nested structure for {source_table}")
                        return nested_data
                    else:
                        print(f"  ⚠️  API returned unexpected data format for {source_table}: {type(data)}")
                        # Show first 200 chars of data for debugging
                        data_preview = str(data)[:200] + '...' if len(str(data)) > 200 else str(data)
                        print(f"  Data preview: {data_preview}")
                        
                        # Try to convert to list if possible
                        if isinstance(data, dict):
                            # If it's a dict with list-like structure, try to extract
                            for key, value in data.items():
                                if isinstance(value, list):
                                    print(f"  Found list in key '{key}', using that")
                                    return value
                            # If no list found, return dict as single item
                            print(f"  Converting dict to single-item list")
                            return [data]
                except json.JSONDecodeError as e:
                    print(f"  ❌ JSON decode error: {e}")
                    print(f"  📄 Raw response preview: {response.text[:300]}...")
                    return None
                    # Return as single-item list if it's a dict/object
                    return []
                    
            elif response.status_code == 404:
                 _moph_consecutive_errors += 1
                 print(f"  ❌ API endpoint not found for {source_table} (404)")
                 print(f"  📈 Consecutive errors: {_moph_consecutive_errors}")
                 
                 # Show detailed response content for debugging
                 print(f"  🔍 Full response headers: {dict(response.headers)}")
                 try:
                     error_content = response.text[:500] + '...' if len(response.text) > 500 else response.text
                     print(f"  📄 Error response body: {error_content}")
                 except:
                     print(f"  ❌ Could not read error response")
                 
                 # Show what a browser might see
                 print(f"  🌐 Browser test URL: {url}")
                 print(f"  💡 Try opening this URL in your browser to compare")
                 print(f"  🔧 Possible issues: API endpoint changed, authentication required, or rate limiting")
                 
                 # If this is the first 404, try with fresh session on next attempt
                 if attempt == 0 and _moph_consecutive_errors <= 3:
                     print(f"  🔄 Will retry with fresh session on next attempt")
                     reset_moph_session()
                 
                 # Return empty list to indicate permanent failure
                 return []
                
            elif response.status_code == 500:
                _moph_consecutive_errors += 1
                print(f"  ⚠️  Server error for {source_table} (500), attempt {attempt + 1}/{max_retries}")
                print(f"  📈 Consecutive errors: {_moph_consecutive_errors}")
                
                # Try session reset if we're getting multiple 500s
                if _moph_consecutive_errors >= 5:
                    print(f"  🔄 Resetting session due to consecutive server errors")
                    reset_moph_session()
                
                if attempt < max_retries - 1:
                    import time
                    time.sleep(2 ** attempt)  # Exponential backoff
                    continue
                    
            else:
                _moph_consecutive_errors += 1
                print(f"  ❌ Error fetching API for {source_table} (Year: {year}): {response.status_code}")
                print(f"  📈 Consecutive errors: {_moph_consecutive_errors}")
                return None
                
        except requests.exceptions.Timeout:
            _moph_consecutive_errors += 1
            print(f"  ⏱️  Timeout for {source_table}, attempt {attempt + 1}/{max_retries}")
            print(f"  📈 Consecutive errors: {_moph_consecutive_errors}")
            
            # Reset session on timeout to clear any stuck connections
            if attempt > 0:
                print(f"  🔄 Resetting session due to timeout")
                reset_moph_session()
            
            if attempt < max_retries - 1:
                import time
                time.sleep(2 ** attempt)  # Exponential backoff
                continue
                
        except requests.exceptions.ConnectionError:
            _moph_consecutive_errors += 1
            print(f"  🔌 Connection error for {source_table}, attempt {attempt + 1}/{max_retries}")
            print(f"  📈 Consecutive errors: {_moph_consecutive_errors}")
            
            # Reset session on connection error
            if attempt > 0:
                print(f"  🔄 Resetting session due to connection error")
                reset_moph_session()
            
            if attempt < max_retries - 1:
                import time
                time.sleep(2 ** attempt)  # Exponential backoff
                continue
                
        except Exception as e:
            _moph_consecutive_errors += 1
            print(f"  ❌ Exception fetching API for {source_table}: {e}")
            print(f"  📈 Consecutive errors: {_moph_consecutive_errors}")
            return None
    
    print(f"  ❌ Failed to fetch {source_table} after {max_retries} attempts")
    return None

def main(force_update=False):
    global _moph_consecutive_errors
    
    app = Flask(__name__)
    app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///site.db'
    app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
    db.init_app(app)
    
    with app.app_context():
        db.create_all()
        
        # Reset session at start of bulk sync
        reset_moph_session()
        
        # 1. Fetch KPI Keys
        print("Fetching KPI Keys from Google Sheets...")
        kpi_keys = fetch_kpi_keys()
        print(f"Found {len(kpi_keys)} KPI keys.")
        
        # 2. Load Health Office Mapping
        print("Loading Health Office data...")
        hospcode_to_name = load_health_office()
        print(f"Loaded {len(hospcode_to_name)} hospital mappings.")
        
        # 3. Process each KPI
        total_records = 0
        total_kpis = len(kpi_keys)
        consecutive_errors = 0  # Track consecutive errors for rate limiting detection
        
        for i, kpi in enumerate(kpi_keys):
            source_table = kpi.get('source_table')
            if not source_table:
                continue
            
            kpi_id = kpi.get('id')
            report_name = kpi.get('report_name')
            kpi_selected = kpi.get('kpi_selected', '').lower()
                
            # Check if we should skip
            existing_kpi = KPIKey.query.filter_by(id=kpi_id).first()
            
            if existing_kpi:
                # Update kpi_selected status from sheet
                existing_kpi.kpi_selected = kpi_selected
                
                if kpi_selected != 'yes':
                    print(f"[{i+1}/{total_kpis}] Skipping {source_table} - NOT SELECTED.")
                    db.session.commit()
                    continue

                # Force update logic - override skip conditions
                if force_update:
                    print(f"[{i+1}/{total_kpis}] FORCE UPDATE: Processing {source_table} despite status...")
                    # Reset status to allow update
                    if existing_kpi.status in ['obsolete', 'empty', 'no_data', 'api_not_found', 'connection_failed']:
                        existing_kpi.status = 'active'
                        print(f"  Status reset from {existing_kpi.status} to active")
                else:
                    # Normal skip logic
                    if existing_kpi.status == 'obsolete':
                        print(f"[{i+1}/{total_kpis}] Skipping {source_table} - Mark as OBSOLETE.")
                        continue
                    if existing_kpi.status == 'empty':
                        print(f"[{i+1}/{total_kpis}] Skipping {source_table} - Previously EMPTY.")
                        continue
                    if existing_kpi.status == 'no_data':
                        print(f"[{i+1}/{total_kpis}] Skipping {source_table} - Previously NO_DATA.")
                        continue
                    if existing_kpi.status == 'api_not_found':
                        print(f"[{i+1}/{total_kpis}] Skipping {source_table} - API endpoint not found (404).")
                        continue
                    if existing_kpi.status == 'connection_failed':
                        print(f"[{i+1}/{total_kpis}] Skipping {source_table} - Previous connection failed.")
                        continue
                    if existing_kpi.status == 'active' and existing_kpi.last_sync and existing_kpi.last_sync.date() == datetime.now().date():
                        print(f"[{i+1}/{total_kpis}] Skipping {source_table} - Already synced today.")
                        continue
            else:
                # Create new KPI entry
                existing_kpi = KPIKey(
                    id=kpi_id,
                    report_id=kpi.get('report_id'),
                    report_name=report_name,
                    source_table=source_table,
                    main_report_name=kpi.get('main_report_name'),
                    category_name=kpi.get('category_name'),
                    parent_category_id=kpi.get('parent_category_id'),
                    kpi_mini=kpi.get('kpi_mini'),
                    kpi_selected=kpi_selected,
                    status='active'
                )
                db.session.add(existing_kpi)

                if kpi_selected != 'yes':
                    print(f"[{i+1}/{total_kpis}] Skipping {source_table} - NOT SELECTED.")
                    db.session.commit()
                    continue
            
            # 4. Fetch MOPH Data
            print(f"Fetching MOPH data for {source_table} ({report_name})...")
            print(f"  🔍 URL: https://opendata.moph.go.th/api/report_data/{source_table}/2569")
            print(f"  📊 Request {i+1}/{total_kpis} (Global consecutive errors: {_moph_consecutive_errors})")
            
            # Check if we should force fresh session for problematic endpoints
            force_fresh = False
            if source_table == 's_kpi_dental41' or _moph_consecutive_errors >= 5:
                force_fresh = True
                print(f"  🔄 Forcing fresh session for {source_table}")
            
            moph_data = fetch_moph_data(source_table, year='2569', force_fresh_session=force_fresh)
            
            existing_kpi.last_sync = datetime.now()
            
            if moph_data is not None and isinstance(moph_data, list):
                count = len(moph_data)
                existing_kpi.last_count = count
                consecutive_errors = 0  # Reset local error counter on success
                
                if count == 0:
                    # Empty response - could be no data or API endpoint issue
                    existing_kpi.status = 'no_data'
                    print(f"  ⚠️  No data returned for {source_table} (marked as NO_DATA).")
                else:
                    # Check if obsolete
                    if is_data_obsolete(moph_data):
                        existing_kpi.status = 'obsolete'
                        print(f"  ⚠️  Marked {source_table} as OBSOLETE (No updates for > 1 year).")
                    else:
                        existing_kpi.status = 'active'
                        print(f"  ✅ Successfully updated {source_table} with {count} records.")
                    
                    # Process records
                    # Clear old data for this source_table to avoid duplicates
                    ReportData.query.filter_by(source_table=source_table).delete()
                    
                    for item in moph_data:
                        hospcode = item.get('hospcode')
                        if hospcode:
                            hospcode = str(hospcode)
                            hos_name = hospcode_to_name.get(hospcode, "Unknown")
                            
                            new_report_data = ReportData(
                                source_table=source_table,
                                year='2569',
                                hospcode=hospcode,
                                hos_name=hos_name,
                                data_json=item
                            )
                            db.session.add(new_report_data)
                            total_records += 1
                            
            elif moph_data == []:  # Empty list returned (404 or permanent failure)
                consecutive_errors += 1
                existing_kpi.status = 'api_not_found'
                existing_kpi.last_count = 0
                print(f"  ❌ API endpoint not found for {source_table} (marked as API_NOT_FOUND).")
                print(f"  📈 Local consecutive errors: {consecutive_errors}")
                print(f"  📈 Global consecutive errors: {_moph_consecutive_errors}")
                
                # Add longer delay if we're getting multiple consecutive errors
                if consecutive_errors >= 3 or _moph_consecutive_errors >= 5:
                    print(f"  ⏱️  Adding extra delay due to consecutive errors...")
                    import time
                    time.sleep(3)  # 3 second delay after multiple errors
                
            else:  # None returned (network/connection issues)
                consecutive_errors += 1
                existing_kpi.status = 'connection_failed'
                print(f"  ❌ Failed to fetch data for {source_table} (marked as CONNECTION_FAILED).")
                print(f"  📈 Local consecutive errors: {consecutive_errors}")
                print(f"  📈 Global consecutive errors: {_moph_consecutive_errors}")
                
                # Add longer delay if we're getting multiple consecutive errors
                if consecutive_errors >= 3 or _moph_consecutive_errors >= 5:
                    print(f"  ⏱️  Adding extra delay due to consecutive errors...")
                    import time
                    time.sleep(3)  # 3 second delay after multiple errors
                
            # Add sync summary
            sync_status = existing_kpi.status or 'unknown'
            last_count = existing_kpi.last_count or 0
            print(f"  📊 Sync result: {sync_status} ({last_count} records)")
            
            db.session.commit()
            
            # Add small delay between requests to prevent rate limiting
            import time
            time.sleep(0.5)  # 500ms delay between API requests
        
        # Print status summary
        print("\n" + "="*60)
        print("📈 SYNC STATUS SUMMARY")
        print("="*60)
        
        # Get status counts
        status_counts = {}
        for kpi in KPIKey.query.all():
            status = kpi.status or 'unknown'
            status_counts[status] = status_counts.get(status, 0) + 1
        
        print(f"Total KPIs: {sum(status_counts.values())}")
        print("Status breakdown:")
        for status, count in sorted(status_counts.items()):
            status_emoji = {
                'active': '🟢',
                'obsolete': '🟡', 
                'empty': '⚪',
                'no_data': '⚫',
                'api_not_found': '🔴',
                'connection_failed': '🔌'
            }.get(status, '❓')
            print(f"  {status_emoji} {status}: {count}")
        
        print(f"\n✅ Data sync completed. Total records added/updated: {total_records}")
        print("="*60)

def test_endpoint(source_table, year='2569'):
    """Test a specific endpoint with detailed debugging"""
    print(f"\n🔍 TESTING ENDPOINT: {source_table}")
    print("="*60)
    
    url = f"https://opendata.moph.go.th/api/report_data/{source_table}/{year}"
    
    # Enhanced browser headers
    headers = {
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36',
        'Accept': 'application/json, text/plain, */*',
        'Accept-Language': 'en-US,en;q=0.9,th;q=0.8',
        'Accept-Encoding': 'gzip, deflate, br',
        'Connection': 'keep-alive',
        'Cache-Control': 'no-cache',
        'Referer': 'https://opendata.moph.go.th/',
        'Origin': 'https://opendata.moph.go.th',
        'Sec-Fetch-Dest': 'empty',
        'Sec-Fetch-Mode': 'cors',
        'Sec-Fetch-Site': 'same-origin',
        'DNT': '1',
        'Upgrade-Insecure-Requests': '1'
    }
    
    print(f"📡 URL: {url}")
    print(f"📋 Headers: {json.dumps(headers, indent=2)}")
    
    try:
        response = requests.get(url, headers=headers, timeout=30)
        
        print(f"\n📊 RESPONSE DETAILS:")
        print(f"Status Code: {response.status_code}")
        print(f"Response Time: {response.elapsed.total_seconds():.2f}s")
        print(f"Content-Type: {response.headers.get('content-type', 'unknown')}")
        print(f"Content-Length: {response.headers.get('content-length', 'unknown')}")
        print(f"Server: {response.headers.get('server', 'unknown')}")
        print(f"Date: {response.headers.get('date', 'unknown')}")
        print(f"Connection: {response.headers.get('connection', 'unknown')}")
        print(f"Cache-Control: {response.headers.get('cache-control', 'unknown')}")
        print(f"Access-Control-Allow-Origin: {response.headers.get('access-control-allow-origin', 'unknown')}")
        
        if response.status_code == 200:
            try:
                data = response.json()
                print(f"\n✅ SUCCESS - Data received:")
                print(f"Data type: {type(data)}")
                print(f"Response size: {len(response.text)} characters")
                
                if isinstance(data, list):
                    print(f"Records count: {len(data)}")
                    if len(data) > 0:
                        print(f"First record keys: {list(data[0].keys()) if data else 'N/A'}")
                elif isinstance(data, dict):
                    print(f"Dict keys: {list(data.keys())}")
                    if 'data' in data and isinstance(data['data'], list):
                        print(f"Nested data count: {len(data['data'])}")
                
                return data
                
            except json.JSONDecodeError as e:
                print(f"\n❌ JSON Decode Error: {e}")
                print(f"Raw response (first 500 chars):")
                print(response.text[:500])
                return None
                
        else:
            print(f"\n❌ ERROR - Status {response.status_code}")
            print(f"Error response (first 500 chars):")
            print(response.text[:500])
            
            # Additional debugging for 404s
            if response.status_code == 404:
                print(f"\n🔧 404 DEBUGGING:")
                print(f"- URL exists: {url}")
                print(f"- Try copying this URL to your browser: {url}")
                print(f"- Check if the endpoint name is correct: {source_table}")
                print(f"- Verify the year parameter: {year}")
                
            return None
            
    except requests.exceptions.Timeout:
        print(f"\n⏱️  TIMEOUT ERROR - Request timed out after 30 seconds")
        return None
        
    except requests.exceptions.ConnectionError as e:
        print(f"\n🔌 CONNECTION ERROR: {e}")
        return None
        
    except Exception as e:
        print(f"\n❌ UNEXPECTED ERROR: {e}")
        return None

if __name__ == "__main__":
    import argparse
    
    parser = argparse.ArgumentParser(description='Fetch MOPH KPI data')
    parser.add_argument('--force', '-f', action='store_true', 
                       help='Force update all KPIs regardless of status')
    parser.add_argument('--reset-status', '-r', action='store_true',
                       help='Reset all KPI statuses to active before updating')
    parser.add_argument('--test', '-t', type=str, metavar='ENDPOINT',
                       help='Test a specific endpoint (e.g., s_dental_54)')
    parser.add_argument('--test-year', type=str, default='2569', metavar='YEAR',
                       help='Year to test with (default: 2569)')
    
    args = parser.parse_args()
    
    if args.test:
        print(f"Testing endpoint: {args.test}")
        test_endpoint(args.test, args.test_year)
    elif args.reset_status:
        print("Resetting all KPI statuses to active...")
        app = Flask(__name__)
        app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///site.db'
        app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
        db.init_app(app)
        
        with app.app_context():
            # Reset all statuses to active
            KPIKey.query.update({'status': 'active'})
            db.session.commit()
            print("All KPI statuses reset to active.")
        
        print(f"Starting data fetch with force_update={args.force}")
        main(force_update=args.force)
    else:
        print(f"Starting data fetch with force_update={args.force}")
        main(force_update=args.force)
