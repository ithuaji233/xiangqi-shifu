import py7zr, os, sys
src = r"d:\pj\xq\xiangqi-shifu\bin\Pikafish.2026-09-06.7z"
with py7zr.SevenZipFile(src) as z:
    names = z.getnames()
    print(len(names), "entries"); print("\n".join(names[:40]))
    z.extractall(r"d:\pj\xq\xiangqi-shifu\bin\_extract")
