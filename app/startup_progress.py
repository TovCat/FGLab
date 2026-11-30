"""Small, atomic progress sidecar shared by the native and Qt startup views."""
import os
from pathlib import Path
import re


def publish(percent, label, *, canvas_steps=(), completed=0):
    percent = max(0, min(100, int(percent)))
    label = ' '.join(str(label).split())[:250]
    path = os.environ.get('FGLAB_STARTUP_PROGRESS')
    if path:
        target = Path(path)
        temporary = target.with_name(target.name + '.' + str(os.getpid()) + '.tmp')
        try:
            packet=f'FGLAB_PROGRESS 1\n{percent}\n{label}\n'
            steps=[' '.join(str(step).split())[:64] for step in canvas_steps][:12]
            if steps:
                packet+=f'FGLAB_CANVASES 1\n{len(steps)}\n{min(len(steps),max(0,completed))}\n'+'\n'.join(steps)+'\n'
            # Text mode converts LF to CRLF on Windows. The wire format uses
            # UTF-8 bytes and maps identically in the native and Python readers.
            temporary.write_bytes(packet.encode('utf8'))
            os.replace(temporary, target)
        except OSError:
            # A progress display must never fail installation or mask its error.
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass
    return percent, label


def read_progress(path):
    try:
        lines = Path(path).read_text(encoding='utf8').splitlines()
        if len(lines) >= 3 and lines[0] == 'FGLAB_PROGRESS 1':
            value = int(lines[1])
            if 0 <= value <= 100:
                return value, lines[2][:250]
    except (OSError, ValueError, TypeError):
        pass
    return None


class Stage:
    def __init__(self, start, end, label, log=print, *, estimated=False):
        self.start, self.end, self.label = start, end, label
        self.value = start
        self.estimated = estimated
        publish(start, label)
        log('\n=== ' + label + ' ===\n')

    def update(self, line):
        # These are actual completion counters, not elapsed-time guesses.
        match = re.search(r'\[(\d+)\s*/\s*(\d+)\]', line)
        if match and int(match[2]) > 0:
            fraction = min(1., int(match[1]) / int(match[2]))
            value = self.start + int((self.end - self.start - 1) * fraction)
            self.value = max(self.value, value)
            publish(self.value, self.label)
        if not self.estimated:
            return line
        for marker, fraction in [('Solving environment:', .08), ('Downloading and Extracting Packages:', .2),
                                 ('Preparing transaction:', .7), ('Verifying transaction:', .8),
                                 ('Executing transaction:', .9)]:
            if marker in line:
                self.value = max(self.value, self.start + int((self.end - self.start - 1) * fraction))
                publish(self.value, self.label)
        return line

    def complete(self):
        publish(self.end, self.label)
