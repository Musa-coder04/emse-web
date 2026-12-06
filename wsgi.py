"""Local entry point.
    python wsgi.py                 # dev server on http://127.0.0.1:5000
    flask --app wsgi train-subject --sub POR101 --ds 1
"""
from app import create_app

app = create_app()

if __name__ == "__main__":
    app.run(host="127.0.0.1", port=5000, debug=True)
