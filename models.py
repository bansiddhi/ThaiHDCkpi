from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()

class KPIKey(db.Model):
    id = db.Column(db.String(50), primary_key=True)
    report_id = db.Column(db.String(50))
    report_name = db.Column(db.String(255))
    source_table = db.Column(db.String(100))
    main_report_name = db.Column(db.String(255))
    category_name = db.Column(db.String(255))
    parent_category_id = db.Column(db.String(50))
    kpi_mini = db.Column(db.String(50))
    kpi_selected = db.Column(db.String(50))
    last_sync = db.Column(db.DateTime)
    last_count = db.Column(db.Integer, default=-1) # -1 means never fetched
    status = db.Column(db.String(20), default='active') # active, empty, obsolete

class ReportData(db.Model):
    id = db.Column(db.Integer, primary_key=True, autoincrement=True)
    source_table = db.Column(db.String(100))
    year = db.Column(db.String(4))
    hospcode = db.Column(db.String(10))
    hos_name = db.Column(db.String(255))
    # Add other fields dynamically or as a JSON blob if they vary
    data_json = db.Column(db.JSON)
