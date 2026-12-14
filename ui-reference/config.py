
import os

BASE_DIR = os.path.abspath(os.path.dirname(__file__))

class Config:
    # Flask Configuration
    SECRET_KEY = "openflow-ai-secret-key"
    DEBUG = True

    # Upload Configuration
    UPLOAD_FOLDER = os.path.join(BASE_DIR, "uploads")
    MAX_CONTENT_LENGTH = 16 * 1024 * 1024  # 16 MB

    ALLOWED_EXTENSIONS = {"png", "jpg", "jpeg", "pdf"}

    # MySQL Database Configuration
    MYSQL_HOST = "localhost"
    MYSQL_USER = "root"
    MYSQL_PASSWORD = ""
    MYSQL_DATABASE = "openflow_ai"
    MYSQL_PORT = 3306
