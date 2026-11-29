"""Download one video from the Drive folder (by file id) so it can be reviewed. Usage: python fetch_video.py <file_id>"""
import sys
import main

_, drive = main.google_services()
main.download(drive, sys.argv[1], "video.mp4")
