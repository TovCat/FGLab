"""Keep timestamps, omit native file labels; raw calculation artifacts stay intact."""
import re,time

def display(line,stamp=None):
    line=str(line)
    # Older/raw native streams use [ORCA <full path>], [ORCA: path], etc.
    match=re.match(r'^\[(?:ORCA|OCC)(?:[ :·].*?)?\]\s?(.*)$',line)
    if match:return '['+time.strftime('%H:%M:%S',time.localtime(stamp or time.time()))+'] '+match[1]
    return line
