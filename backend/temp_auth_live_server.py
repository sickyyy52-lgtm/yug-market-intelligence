import sys
sys.path.insert(0, r"C:\Users\Len\OneDrive\Desktop\YugV1-Windows\Yug V1\backend")
sys.path.insert(0, r"C:\Users\Len\OneDrive\Desktop\YugV1-Windows\Yug V1\backend\.venv-win\Lib\site-packages")
import uvicorn
uvicorn.run('services.yug_api.main:app', host='127.0.0.1', port=8000, log_level='info')
