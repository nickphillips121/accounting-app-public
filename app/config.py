import os

class Config:
    SECRET_KEY = os.environ.get("SECRET_KEY","dev-secret-key")
    SQLALCHEMY_DATABASE_URI = os.environ.get("DATABASE_URL","sqlite:///accounting.sqlite3")
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    BASE_CURRENCY = "GBP"
    YEAR_END_MONTH = 8  # August
    REPORTING_YEAR_END_MONTH = 8    # default 8  (Aug)
    REPORTING_YEAR_END_DAY = 31     # default 31 (31 Aug)
    PL_YEAR_START_MONTH = 9         # default 9  (Sep)
    PL_YEAR_START_DAY = 1           # default 1
    COMPARATIVE_OFFSET_YEARS = 1    # default 1 year back
    REPORTS_LINE_DATE_COLUMN = "date"
    BACKUP_KEEP = 30
