"""Open the latest successful private audio experiment in the owner's Comet."""
import json,os,subprocess
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
def main():
 pointer=ROOT/'private/transition-audition/latest.json'
 if not pointer.is_file():raise SystemExit('No completed transition test yet.')
 item=json.loads(pointer.read_text(encoding='utf8'));page=Path(item['listen']).resolve()
 if not item.get('passed') or not page.is_file() or not page.is_relative_to((ROOT/'private/transition-audition').resolve()):raise SystemExit('Invalid test result.')
 comet=Path(os.environ.get('LOCALAPPDATA',''))/'Perplexity/Comet/Application/comet.exe'
 if comet.is_file():subprocess.Popen([str(comet),page.as_uri()])
 else:os.startfile(str(page))
if __name__=='__main__':main()
