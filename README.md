# MOPH KPI Data Dashboard

A comprehensive Flask-based dashboard for fetching, analyzing, and visualizing Thailand Ministry of Public Health (MOPH) KPI data from the Open Data API.

## 🌟 Features

### Data Management
- **Automated Data Fetching**: Bulk sync of 1,000+ KPI endpoints from MOPH Open Data API
- **Smart Session Management**: Enhanced error handling with session reset and header rotation
- **Database Storage**: SQLite database with SQLAlchemy ORM for efficient data management
- **Real-time Updates**: Configurable sync intervals with status tracking

### Dashboard & Visualization
- **Interactive Dashboard**: 2D card-based layout with hospital performance metrics
- **Regional Statistics**: Area-based performance analysis and comparisons
- **Export Functionality**: CSV export with progress tracking and summary reporting
- **Responsive Design**: Modern web interface with real-time data updates

### Advanced Features
- **State-Dependent Error Handling**: Resolves API endpoint issues through intelligent session management
- **Header Rotation**: Multiple browser fingerprint variants to prevent blocking
- **Consecutive Error Tracking**: Smart retry logic with exponential backoff
- **Comprehensive Logging**: Detailed sync status and error reporting

## 🚀 Quick Start

### Prerequisites
```bash
pip install flask flask-sqlalchemy requests pandas google-auth google-auth-oauthlib google-auth-httplib2 google-api-python-client
```

### Installation
```bash
# Clone the repository
git clone <your-repo-url>
cd ddu69

# Install dependencies
pip install -r requirements.txt

# Initialize database
python -c "from app import app; from models import db; app.app_context().push(); db.create_all()"
```

### Basic Usage
```bash
# Start the Flask application
python app.py

# Fetch all KPI data (first run)
python fetch_data.py

# Force update all KPIs
python fetch_data.py --force

# Test specific endpoint
python fetch_data.py --test s_kpi_dental41

# Export data to CSV
python export_csv.py --year 2569 --area 10
```

## 📊 Dashboard Overview

### Main Features
- **Hospital Performance Cards**: Individual hospital KPI performance metrics
- **Regional Analysis**: Area-based statistics and comparisons
- **Real-time Updates**: Live data refresh with sync status indicators
- **Export Options**: CSV downloads with customizable filters

### Key Metrics
- **Performance Scores**: Hospital achievement percentages
- **Target vs Result**: KPI completion tracking
- **Regional Rankings**: Area performance comparisons
- **Sync Status**: Data freshness indicators

## 🔧 Core Components

### 1. Data Fetching (`fetch_data.py`)
```python
# Enhanced session management with smart resets
def fetch_moph_data(source_table, year='2569', max_retries=3, force_fresh_session=False):
    """Fetch data from MOPH API with retry logic and session management"""
    
# Global session variables for connection reuse
_moph_session = None
_moph_consecutive_errors = 0
_moph_session_reset_threshold = 10
```

### 2. Data Models (`models.py`)
```python
class KPIKey(db.Model):
    id = db.Column(db.String(50), primary_key=True)
    source_table = db.Column(db.String(100))
    report_name = db.Column(db.String(255))
    last_sync = db.Column(db.DateTime)
    status = db.Column(db.String(20), default='active')

class ReportData(db.Model):
    source_table = db.Column(db.String(100))
    hospcode = db.Column(db.String(10))
    hos_name = db.Column(db.String(255))
    data_json = db.Column(db.JSON)
```

### 3. CSV Export (`export_csv.py`)
```python
# Progress tracking and summary reporting
def print_export_summary(start_time, total_records, successful_exports, failed_exports, errors):
    """Print comprehensive export summary"""
    
# CLI argument support
parser.add_argument('--year', type=str, default='2569', help='Year to export')
parser.add_argument('--area', type=str, help='Specific area code to export')
```

### 4. Flask Application (`app.py`)
```python
# Dashboard data API
@app.route('/api/dashboard-data')
def get_dashboard_data():
    """Get dashboard data with hospital performance and regional statistics"""
```

## 🛠️ Advanced Configuration

### Session Management
The system includes sophisticated session management to handle state-dependent API failures:

- **Header Rotation**: 3 different browser fingerprint variants
- **Consecutive Error Tracking**: Automatic session reset after threshold
- **Smart Retry Logic**: Exponential backoff with session refresh
- **Connection Pool Management**: Efficient connection reuse

### Error Handling
```python
# Enhanced error handling for different scenarios
elif response.status_code == 404:
    _moph_consecutive_errors += 1
    print(f"  ❌ API endpoint not found for {source_table} (404)")
    print(f"  📈 Consecutive errors: {_moph_consecutive_errors}")
    
    # Show detailed response content for debugging
    print(f"  🔍 Full response headers: {dict(response.headers)}")
```

## 📈 Performance Metrics

### Data Processing
- **1,000+ KPI Endpoints**: Full bulk sync capability
- **1.7M+ Records**: Total database records processed
- **Real-time Updates**: Configurable sync intervals
- **Efficient Storage**: JSON-based flexible data structure

### Export Capabilities
- **CSV Export**: Customizable filters (year, area, hospital)
- **Progress Tracking**: Real-time export progress with ETA
- **Summary Reporting**: Comprehensive export statistics
- **Error Handling**: Detailed error logging and recovery

## 🔍 Debugging & Testing

### Test Scripts
```bash
# Rate limiting analysis
python test_rate_limiting.py

# Session state debugging
python debug_session_state.py

# Specific endpoint testing
python fetch_data.py --test s_kpi_dental41
```

### Monitoring
- **Sync Status Tracking**: Real-time status updates
- **Error Logging**: Detailed error reporting
- **Performance Metrics**: Response time and success rate tracking
- **Session State Monitoring**: Connection health indicators

## 🌐 API Integration

### MOPH Open Data API
- **Base URL**: `https://opendata.moph.go.th/api/report_data/`
- **Authentication**: No API key required
- **Rate Limiting**: Smart handling with session management
- **Data Format**: JSON with hospital-specific KPI data

### Google Sheets Integration
- **KPI Configuration**: Centralized KPI metadata management
- **Real-time Updates**: Dynamic KPI list synchronization
- **Status Tracking**: KPI selection and filtering

## 📋 Command Line Interface

### Main Commands
```bash
# Fetch all KPI data
python fetch_data.py [--force] [--reset-status]

# Test specific endpoint
python fetch_data.py --test ENDPOINT [--test-year YEAR]

# Export data to CSV
python export_csv.py [--year YEAR] [--area AREA] [--hospital HOSPITAL]

# Database operations
python -c "from models import *; # your code here"
```

### Options
- `--force, -f`: Force update all KPIs regardless of status
- `--reset-status, -r`: Reset all KPI statuses to active
- `--test ENDPOINT`: Test a specific endpoint
- `--test-year YEAR`: Year to test with (default: 2569)
- `--year YEAR`: Year to export (default: 2569)
- `--area AREA`: Specific area code to export
- `--hospital HOSPITAL`: Specific hospital code to export

## 🔒 Security & Best Practices

### Data Protection
- **Local Database**: All data stored locally in SQLite
- **No Sensitive Data**: Only public KPI data is processed
- **Secure Headers**: Proper browser fingerprinting
- **Session Management**: Secure connection handling

### Performance Optimization
- **Connection Reuse**: Efficient session management
- **Batch Processing**: Bulk operations for large datasets
- **Caching**: Smart data caching and refresh strategies
- **Error Recovery**: Robust error handling and retry logic

## 🤝 Contributing

1. Fork the repository
2. Create a feature branch (`git checkout -b feature/amazing-feature`)
3. Commit your changes (`git commit -m 'Add some amazing feature'`)
4. Push to the branch (`git push origin feature/amazing-feature`)
5. Open a Pull Request

## 📝 License

This project is licensed under the MIT License - see the [LICENSE](LICENSE) file for details.

## 🙏 Acknowledgments

- **MOPH Open Data**: Thailand Ministry of Public Health for providing the open data API
- **Flask Community**: For the excellent web framework
- **Google APIs**: For Sheets integration capabilities

## 📞 Support

For support and questions:
- Create an issue in the GitHub repository
- Check the documentation and examples
- Review the test scripts for debugging guidance

---

**⭐ Star this repository if you find it helpful!**