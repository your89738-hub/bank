
from flask import Flask, render_template, jsonify
from flask_cors import CORS
from config import Config
import os

app = Flask(__name__)

app.config.from_object(Config)
CORS(app)

os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)

# Frontend Home Page
@app.route("/")
def home():
    return render_template("index.html")

# Dashboard API
@app.route("/api/dashboard")
def dashboard():
    return jsonify({
        "total_customers": 120,
        "total_applications": 85,
        "pending_applications": 15,
        "completed_applications": 70
    })
if __name__ == "__main__":
    app.run(debug=True, port=5000)

