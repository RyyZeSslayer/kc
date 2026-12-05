import argparse
import sqlite3
from pathlib import Path
from datetime import datetime
from db import DB, initialize, reset_state, read_state
p=argparse.ArgumentParser(description='Restore original training dataset, retaining a backup.')
p.add_argument('--yes',action='store_true',help='Confirm replacement of the current data')
a=p.parse_args()
if not a.yes:p.error('Specify --yes to confirm resetting the database')
initialize()
backup=DB.with_name('backup-'+datetime.now().strftime('%Y%m%d-%H%M%S-%f')+'.db')
with sqlite3.connect(DB) as source, sqlite3.connect(backup) as target:source.backup(target)
rev=reset_state();state=read_state()['state']
print(f'Reset complete: {len(state["appeals"])} appeals, revision {rev}. Backup: {backup}')
