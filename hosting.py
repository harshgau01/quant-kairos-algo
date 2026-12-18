"""Explicit environment separation; hosted profiles can never use production private REST."""
import os
from pathlib import Path
def load_environment():
    # Local .env only; Render env settings override values from file.
    try:
        from dotenv import load_dotenv
        load_dotenv(Path(__file__).with_name('.env'),override=False)
    except ImportError:pass
def profile():
    p=os.getenv('KAIROS_PROFILE','virtual' if os.getenv('RENDER') else 'local').strip().lower()
    if p not in ('local','virtual','testnet'):raise ValueError('Invalid KAIROS_PROFILE')
    if os.getenv('RENDER'):
        if p=='local':raise ValueError('Render must use the virtual demo profile')
        # Migrate legacy testnet deployments without contacting any private API.
        return 'virtual'
    return p
def settings():
    p=profile()
    root=Path(os.getenv('KAIROS_DATA_DIR') or Path(__file__).parent)
    if p!='local':root=root/p
    root.mkdir(parents=True,exist_ok=True)
    return p,root
def autostart_settings():
    if profile()=='local' or os.getenv('DEMO_AUTOSTART','false').lower()!='true':return None
    # No default risk/trade selection. All parameters must be explicitly configured.
    required=['DEMO_SYMBOL','DEMO_TFS','DEMO_QTY','DEMO_LEVERAGE','DEMO_DAILY_LOSS','DEMO_RR','DEMO_SL_RULE']
    if any(not os.getenv(k) for k in required):raise ValueError('Complete DEMO_* settings before enabling autostart')
    return dict(symbol=os.environ['DEMO_SYMBOL'],tfs=[int(x.strip()) for x in os.environ['DEMO_TFS'].split(',')],qty=os.environ['DEMO_QTY'],leverage=os.environ['DEMO_LEVERAGE'],limit=os.environ['DEMO_DAILY_LOSS'],ratio=os.environ['DEMO_RR'],sl_rule=os.environ['DEMO_SL_RULE'],sl_pct=os.getenv('DEMO_SL_PCT',''),live=True,confirm=True)
