"""Private local profile with a portable, nonpersonal example for new clones."""
import json
from pathlib import Path
from Programs.paths import ROOT

path = ROOT / 'Packages' / 'candidate_profile.json'
if not path.exists():
    path = Path(__file__).resolve().parents[2] / 'Packages' / 'candidate_profile.example.json'
PROFILE = json.loads(path.read_text(encoding='utf8'))
