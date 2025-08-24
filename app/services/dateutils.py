from datetime import date, datetime

def parse_iso(d: str):
    if not d:
        return None
    if isinstance(d, date):
        return d
    return datetime.strptime(d, "%Y-%m-%d").date()

def prior_year_end_aug31(as_of):
    # Given a date, return Aug 31 of the prior fiscal year relative to that date.
    # If as_of is exactly Aug 31, prior is previous year's Aug 31.
    as_of = parse_iso(as_of)
    year = as_of.year - 1 if (as_of.month, as_of.day) >= (9,1) else as_of.year - 1
    # Regardless, prior year-end is always Aug 31 of previous year
    return date(year, 8, 31)
