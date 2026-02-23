import pandas as pd
import sqlite3
import os
import json
import time
import argparse
import logging
from datetime import datetime
from flask import Flask
from models import db, KPIKey, ReportData
from dotenv import load_dotenv
from google.oauth2 import service_account
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S'
)
logger = logging.getLogger(__name__)

load_dotenv()

def get_google_sheets_service(max_retries=3):
    """Get Google Sheets service with retry logic for connection issues"""
    for attempt in range(max_retries):
        try:
            logger.info(f"🔐 Connecting to Google Sheets API (attempt {attempt + 1}/{max_retries})...")
            service_account_info = json.loads(os.getenv('GOOGLE_SERVICE_ACCOUNT_JSON'))
            credentials = service_account.Credentials.from_service_account_info(service_account_info)
            service = build('sheets', 'v4', credentials=credentials)
            logger.info("✅ Successfully connected to Google Sheets API")
            return service
        except Exception as e:
            logger.warning(f"⚠️  Failed to connect to Google Sheets API (attempt {attempt + 1}): {e}")
            if attempt < max_retries - 1:
                wait_time = 2 ** attempt  # Exponential backoff
                logger.info(f"⏱️  Waiting {wait_time} seconds before retry...")
                time.sleep(wait_time)
            else:
                logger.error(f"❌ Failed to connect to Google Sheets API after {max_retries} attempts")
                raise
    return None

def upload_to_google_sheets(df, spreadsheet_id, sheet_name, max_retries=3):
    """Upload DataFrame to Google Sheets with enhanced error handling and progress tracking"""
    logger.info(f"📤 Starting upload to Google Sheets: {sheet_name}")
    logger.info(f"📊 DataFrame shape: {df.shape}")
    
    service = get_google_sheets_service()
    
    # Columns that must remain strings to preserve leading zeros
    string_cols = ['hospcode', 'areacode', 'province', 'date_com']
    
    # Create a copy to avoid modifying the original df
    df_upload = df.copy()
    
    # Ensure ID columns are strings
    for col in string_cols:
        if col in df_upload.columns:
            df_upload[col] = df_upload[col].astype(str)
            logger.debug(f"🔤 Converted {col} to string type for {len(df_upload)} rows")
            
    # Prepare data for Google Sheets
    values = [df_upload.columns.tolist()]
    
    # Get indices of string columns to prepend ' to force text format
    col_indices = {col: i for i, col in enumerate(df_upload.columns)}
    string_indices = [col_indices[col] for col in string_cols if col in col_indices]
    
    logger.info(f"📋 Preparing {len(df_upload)} rows for upload...")
    
    for row_idx, row in enumerate(df_upload.values.tolist()):
        if row_idx % 1000 == 0 and row_idx > 0:
            logger.info(f"  📊 Processed {row_idx}/{len(df_upload)} rows...")
            
        # Convert each element to a native Python type
        clean_row = []
        for i, val in enumerate(row):
            if pd.isna(val):
                clean_row.append("")
            elif i in string_indices:
                # Prepend ' to force Google Sheets to treat as text (preserving leading zeros)
                clean_row.append(f"'{val}")
            elif isinstance(val, (int, float, str)):
                clean_row.append(val)
            else:
                # Handle numpy types
                try:
                    clean_row.append(val.item())
                except:
                    clean_row.append(str(val))
        values.append(clean_row)
    
    body = {
        'values': values
    }
    
    logger.info(f"📤 Uploading {len(df)} rows to sheet '{sheet_name}'...")
    logger.info(f"📊 Total cells to update: {len(values) * len(values[0])}")
    
    # Clear and upload with retry logic
    for attempt in range(max_retries):
        try:
            logger.info(f"🧹 Clearing sheet '{sheet_name}' (attempt {attempt + 1}/{max_retries})...")
            service.spreadsheets().values().clear(
                spreadsheetId=spreadsheet_id,
                range=f"'{sheet_name}'!A:ZZ"
            ).execute()
            
            logger.info(f"📤 Uploading data to sheet '{sheet_name}'...")
            result = service.spreadsheets().values().update(
                spreadsheetId=spreadsheet_id,
                range=f"'{sheet_name}'!A1",
                valueInputOption='USER_ENTERED',
                body=body
            ).execute()
            
            updated_cells = result.get('updatedCells', 0)
            logger.info(f"✅ Successfully uploaded to {sheet_name}. {updated_cells} cells updated.")
            return updated_cells
            
        except HttpError as e:
            logger.warning(f"⚠️  Google Sheets API error (attempt {attempt + 1}/{max_retries}): {e}")
            if e.resp.status in [429, 500, 502, 503, 504]:  # Rate limiting or server errors
                if attempt < max_retries - 1:
                    wait_time = (2 ** attempt) * 2  # Exponential backoff
                    logger.info(f"⏱️  Waiting {wait_time} seconds before retry...")
                    time.sleep(wait_time)
                    continue
            raise
        except Exception as e:
            logger.warning(f"⚠️  Upload error (attempt {attempt + 1}/{max_retries}): {e}")
            if attempt < max_retries - 1:
                wait_time = (2 ** attempt) * 2
                logger.info(f"⏱️  Waiting {wait_time} seconds before retry...")
                time.sleep(wait_time)
                continue
            raise
    
    logger.error(f"❌ Failed to upload after {max_retries} attempts")
    return 0

def process_hospcode(code):
    if isinstance(code, str) and code.startswith('="') and code.endswith('"'):
        return code[2:-1]
    return str(code)

def get_clean_id(val, length):
    if pd.isna(val) or val == '' or val == 'nan':
        return '0' * length
    # Remove .0 if it's a float-like string
    s = str(val)
    if s.endswith('.0'):
        s = s[:-2]
    return s[-length:].zfill(length)

def export_data_to_csv(output_file='exported_data.csv', province_filter='34', upload_to_sheets=True, verbose=True):
    """Export data with enhanced progress tracking and error handling"""
    
    start_time = time.time()
    export_stats = {
        'total_records': 0,
        'unique_hospcodes': set(),
        'unique_kpis': set(),
        'errors': [],
        'warnings': []
    }
    
    logger.info(f"🚀 Starting data export to {output_file}")
    logger.info(f"📊 Configuration: Province={province_filter}, Upload={upload_to_sheets}")
    
    app = Flask(__name__)
    base_dir = os.path.abspath(os.path.dirname(__file__))
    db_path = os.path.join(base_dir, 'instance', 'site.db')
    app.config['SQLALCHEMY_DATABASE_URI'] = f'sqlite:///{db_path}'
    app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
    db.init_app(app)
    
    df_final = None  # Initialize df_final

    with app.app_context():
        logger.info("📋 Loading health_office.csv...")
        try:
            ho_df = pd.read_csv('health_office.csv', low_memory=False)
            logger.info(f"✅ Loaded {len(ho_df)} health office records")
        except Exception as e:
            logger.error(f"❌ Failed to load health_office.csv: {e}")
            export_stats['errors'].append(f"Failed to load health_office.csv: {e}")
            return None
            
        # Replace long hospital name with short version
        ho_df['ชื่อ'] = ho_df['ชื่อ'].str.replace('โรงพยาบาลส่งเสริมสุขภาพตำบล', 'รพ.สต.', regex=False)
        ho_df['hospcode_clean'] = ho_df['รหัส 5 หลัก'].apply(process_hospcode)
        
        # Drop duplicates to ensure unique mapping for dictionary
        ho_df_unique = ho_df.drop_duplicates(subset='hospcode_clean')
        
        # Get list of hospcodes for specified province
        prov_hospcodes = ho_df_unique[
            ho_df_unique['รหัสจังหวัด'].apply(lambda x: get_clean_id(x, 2)) == province_filter
        ]['hospcode_clean'].tolist()
        
        ho_map = ho_df_unique.set_index('hospcode_clean').to_dict('index')

        logger.info(f"🔍 Querying database for {len(prov_hospcodes)} hospitals in Province {province_filter}...")
        
        try:
            # Join ReportData with KPIKey and filter by kpi_selected and province hospcodes
            results = db.session.query(ReportData, KPIKey).join(
                KPIKey, ReportData.source_table == KPIKey.source_table
            ).filter(
                KPIKey.kpi_selected.ilike('yes'),
                ReportData.hospcode.in_(prov_hospcodes)
            ).all()
            logger.info(f"✅ Found {len(results)} records in database")
        except Exception as e:
            logger.error(f"❌ Database query failed: {e}")
            export_stats['errors'].append(f"Database query failed: {e}")
            return None

        export_rows = []
        
        logger.info(f"📊 Processing {len(results)} records...")
        
        for i, (report, kpi) in enumerate(results):
            if i % 1000 == 0 and i > 0:
                logger.info(f"  📊 Processed {i}/{len(results)} records...")
            
            try:
                data = report.data_json or {}
                hosp_info = ho_map.get(report.hospcode, {})
                
                # Track statistics
                export_stats['unique_hospcodes'].add(report.hospcode)
                export_stats['unique_kpis'].add(kpi.report_id)
                
                # Construct areacode: รหัสจังหวัด(2) + รหัสอำเภอ(2) + รหัสตำบล(2) + หมู่(2)
                prov_id = get_clean_id(hosp_info.get('รหัสจังหวัด', ''), 2)
                amp_id = get_clean_id(hosp_info.get('รหัสอำเภอ', ''), 2)
                tam_id = get_clean_id(hosp_info.get('รหัสตำบล', ''), 2)
                mu_id = get_clean_id(hosp_info.get('หมู่', ''), 2)
                areacode = f"{prov_id}{amp_id}{tam_id}{mu_id}"

                # Format date_com to YYYYMMDDHHMM
                raw_date = data.get('date_com') or data.get('d_update') or data.get('date_update') or ''
                date_com = ''.join(filter(str.isdigit, str(raw_date)))[:12]

                row = {
                    'hospcode': report.hospcode,
                    'ชื่อ': hosp_info.get('ชื่อ', 'Unknown'),
                    'areacode': areacode,
                    'อำเภอ/เขต': hosp_info.get('อำเภอ/เขต', ''),
                    'kpi_code': kpi.report_id,
                    'kpi_mini': kpi.kpi_mini,
                    'id': data.get('id', ''),
                    'date_com': date_com,
                    'b_year': report.year,
                    'target': data.get('target', ''),
                    'result': data.get('result', ''),
                    'year': report.year,
                    'province': prov_id,
                    'result1': data.get('result1', ''),
                    'total': data.get('total', ''),
                    'target1': data.get('target1', ''),
                    'target2': data.get('target2', ''),
                    'result2': data.get('result2', ''),
                    'result10': data.get('result1', ''),
                    'result11': data.get('result2', ''),
                    'result12': data.get('result3', ''),
                    'result01': data.get('result4', ''),
                    'result02': data.get('result5', ''),
                    'result03': data.get('result6', ''),
                    'result04': data.get('result7', ''),
                    'result05': data.get('result8', ''),
                    'result06': data.get('result9', ''),
                    'result07': data.get('result10', ''),
                    'result08': data.get('result11', ''),
                    'result09': data.get('result12', ''),
                    'anc_person': data.get('anc_person', ''),
                    'person_02': data.get('person_02', ''),
                    'person_315': data.get('person_315', ''),
                    'person_612': data.get('person_612', ''),
                    'person_1324': data.get('person_1324', ''),
                    'person_2539': data.get('person_2539', ''),
                    'person_4059': data.get('person_4059', ''),
                    'person_60': data.get('person_60', ''),
                    'รหัส 5 หลัก': report.hospcode
                }
                export_rows.append(row)
                
            except Exception as e:
                logger.warning(f"⚠️  Error processing record {i} (hospcode: {report.hospcode}, kpi: {kpi.report_id}): {e}")
                export_stats['warnings'].append(f"Record {i}: {e}")
                continue
        
        export_stats['total_records'] = len(export_rows)
        logger.info(f"✅ Processed {len(export_rows)} records successfully")

        if export_rows:
            logger.info("📊 Creating DataFrame and performing data aggregation...")
            
            # Define explicit column order - dropping kpi_code, id,'b_year' and รหัส 5 หลัก as requested
            columns = [
                'hospcode', 'ชื่อ', 'areacode', 'อำเภอ/เขต', 'kpi_mini', 
                'date_com', 'target', 'result', 'year', 'province', 
                'result1', 'total', 'target1', 'target2', 'result2', 
                'result10', 'result11', 'result12', 'result01', 'result02', 'result03', 
                'result04', 'result05', 'result06', 'result07', 'result08', 'result09', 
                'anc_person', 'person_02', 'person_315', 'person_612', 'person_1324', 
                'person_2539', 'person_4059', 'person_60'
            ]
            
            # Create temporary DataFrame with all columns for grouping
            temp_cols = columns + ['kpi_code']
            df_export = pd.DataFrame(export_rows)
            
            logger.info(f"📋 DataFrame created with shape: {df_export.shape}")
            
            # --- Sum by hospcode and kpi_code ---
            # Identify numeric columns to sum
            numeric_cols = [
                'target', 'result', 'result1', 'total', 'target1', 'target2', 'result2', 
                'result10', 'result11', 'result12', 'result01', 'result02', 'result03', 
                'result04', 'result05', 'result06', 'result07', 'result08', 'result09', 
                'anc_person', 'person_02', 'person_315', 'person_612', 'person_1324', 
                'person_2539', 'person_4059', 'person_60'
            ]
            
            # Identify columns to group by
            group_cols = ['hospcode', 'kpi_code']
            
            # Other columns to preserve (taking the first occurrence)
            all_raw_cols = df_export.columns.tolist()
            meta_cols = [c for c in all_raw_cols if c not in numeric_cols and c not in group_cols]
            
            logger.info(f"📊 Performing aggregation on {len(numeric_cols)} numeric columns...")
            
            # Convert numeric columns to numeric types, handling errors
            for col in numeric_cols:
                if col in df_export.columns:
                    df_export[col] = pd.to_numeric(df_export[col], errors='coerce').fillna(0).astype(int)
            
            # Also ensure year columns are integers
            for col in ['year']:
                if col in df_export.columns:
                    df_export[col] = pd.to_numeric(df_export[col], errors='coerce').fillna(0).astype(int)
            
            # Perform grouping
            agg_dict = {col: 'first' for col in meta_cols if col in df_export.columns}
            agg_dict.update({col: 'sum' for col in numeric_cols if col in df_export.columns})
            
            df_summed = df_export.groupby(group_cols, as_index=False).agg(agg_dict)
            
            logger.info(f"📊 Aggregation complete. Result shape: {df_summed.shape}")
            
            # Reorder and keep only requested columns
            df_final = df_summed[columns]
            
            logger.info(f"💾 Saving to CSV file: {output_file}")
            df_final.to_csv(output_file, index=False, encoding='utf-8-sig')
            logger.info(f"✅ Successfully exported {len(df_final)} summed records to {output_file}")
            
            # Update final statistics
            export_stats['total_records'] = len(df_final)
            
        else:
            logger.warning("⚠️  No records found to export.")
            export_stats['warnings'].append("No records found to export")
    
    # Print export summary
    duration = time.time() - start_time
    print_export_summary(export_stats, duration)
    
    return df_final

def print_export_summary(stats, duration):
    """Print comprehensive export summary"""
    logger.info("\n" + "="*60)
    logger.info("📊 EXPORT SUMMARY")
    logger.info("="*60)
    logger.info(f"⏱️  Duration: {duration:.2f} seconds")
    logger.info(f"📊 Total Records: {stats['total_records']:,}")
    logger.info(f"🏥 Unique Hospitals: {len(stats['unique_hospcodes']):,}")
    logger.info(f"📈 Unique KPIs: {len(stats['unique_kpis']):,}")
    
    if stats['warnings']:
        logger.warning(f"⚠️  Warnings: {len(stats['warnings'])}")
        for warning in stats['warnings'][:5]:  # Show first 5 warnings
            logger.warning(f"   - {warning}")
        if len(stats['warnings']) > 5:
            logger.warning(f"   ... and {len(stats['warnings']) - 5} more warnings")
    
    if stats['errors']:
        logger.error(f"❌ Errors: {len(stats['errors'])}")
        for error in stats['errors']:
            logger.error(f"   - {error}")
    
    logger.info("="*60)

def main():
    """Main function with command-line argument support"""
    parser = argparse.ArgumentParser(description='Export HDC data to CSV and optionally upload to Google Sheets')
    parser.add_argument('--output', '-o', default='exported_data.csv', 
                       help='Output CSV file name (default: exported_data.csv)')
    parser.add_argument('--province', '-p', default='34',
                       help='Province code to filter (default: 34)')
    parser.add_argument('--no-upload', action='store_true',
                       help='Skip Google Sheets upload')
    parser.add_argument('--sheet-name', default='raw_hdc_all',
                       help='Google Sheets sheet name (default: raw_hdc_all)')
    parser.add_argument('--verbose', '-v', action='store_true',
                       help='Enable verbose logging')
    
    args = parser.parse_args()
    
    # Set logging level based on verbose flag
    if args.verbose:
        logger.setLevel(logging.DEBUG)
    
    logger.info(f"🚀 Starting HDC data export with arguments: {args}")
    
    # Perform export
    start_time = time.time()
    df = export_data_to_csv(
        output_file=args.output,
        province_filter=args.province,
        upload_to_sheets=not args.no_upload
    )
    
    duration = time.time() - start_time
    
    if df is not None:
        logger.info(f"✅ Export completed successfully in {duration:.2f} seconds")
        
        # Upload to Google Sheets if not disabled
        if not args.no_upload:
            spreadsheet_id = os.getenv('UPLOAD_SPREADSHEET_ID')
            if spreadsheet_id:
                logger.info("📤 Uploading to Google Sheets...")
                try:
                    cells_updated = upload_to_google_sheets(df, spreadsheet_id, args.sheet_name)
                    logger.info(f"✅ Upload completed: {cells_updated} cells updated")
                except Exception as e:
                    logger.error(f"❌ Upload failed: {e}")
            else:
                logger.warning("⚠️  No UPLOAD_SPREADSHEET_ID found in environment variables")
        else:
            logger.info("📤 Google Sheets upload skipped (--no-upload flag used)")
    else:
        logger.error("❌ Export failed")
        return 1
    
    return 0

if __name__ == "__main__":
    exit(main())
