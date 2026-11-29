from pathlib import Path

root = Path(__file__).resolve().parent
parts = ('installer-head.txt', 'atm10-manager.py', 'installer-tail.txt')
content = ''.join((root / part).read_text(encoding='utf-8').rstrip(chr(10)) + chr(10) for part in parts)
(root / 'install-atm10-manager.sh').write_bytes(content.encode('utf-8'))
