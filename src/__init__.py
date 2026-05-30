"""MyKos Tracker source package.

The pipeline is split into four independent stages, one module each:

    ingest  -> download raw price data from DOSM
    clean   -> validate and reshape the raw data
    store   -> write the clean data into SQLite
    query   -> read the data back out for reporting
    report  -> turn the query results into an HTML page

Each module can be imported on its own and also run directly
(`python -m src.clean`) to demonstrate what it does.
"""

__version__ = "1.0.0"
