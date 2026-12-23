name: Build EXE

on:
  push:
    branches: [ main ]
  workflow_dispatch:

jobs:
  build:
    runs-on: windows-latest
    steps:
      - name: Checkout
        uses: actions/checkout@v4

      - name: Setup Python
        uses: actions/setup-python@v5
        with:
          python-version: '3.12'

      - name: Install dependencies
        run: |
          python -m pip install --upgrade pip
          pip install pyinstaller pynput pydirectinput

      - name: Build EXE
        run: |
          pyinstaller --noconfirm --onefile --windowed --name MouseRecorder `
            --hidden-import pynput.keyboard._win32 `
            --hidden-import pynput.mouse._win32 `
            --hidden-import pynput._util.win32 `
            --hidden-import pynput._util.win32_vks `
            --hidden-import pydirectinput `
            --hidden-import tkinter `
            --hidden-import tkinter.ttk `
            --hidden-import tkinter.filedialog `
            --hidden-import tkinter.messagebox `
            mouse_recorder.py

      - name: Upload artifact
        uses: actions/upload-artifact@v4
        with:
          name: MouseRecorder-exe
          path: dist/MouseRecorder.exe
          if-no-files-found: error
