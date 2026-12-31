# CineWave Core API

The **CineWave Core API** powers the backend of the CineWave platform, handling all essential movie data, hall configurations, showtimes, and bookings. It ensures accurate, real-time data and reliable service with robust validation and modular architecture.

## ✨ Features

* Full CRUD support for **movies**, **halls**, **showtimes**, and **bookings**
* Prevents double-bookings and invalid seat selections
* Asynchronous MongoDB integration for performance
* Modular and maintainable **FastAPI** project structure
* Interactive API docs available at `/docs`

## 📁 Folder Structure

```text
cinewave-core-api/
├── models/                # Pydantic models (Movie, Hall, Showtime, Booking)
├── services/              # Business logic and DB operations
├── routers/               # API route definitions
├── .env.example           # Example environment configuration
├── .gitignore             # Files to exclude from version control
├── main.py                # FastAPI app entry point
├── README.md              # Project documentation
└── requirements.txt       # Project dependencies
```

## 🚀 Getting Started

### 1. Create a virtual environment

```bash
python -m venv .venv
```

### 2. Activate the virtual environment

#### 🔵 On **macOS/Linux**

```bash
source .venv/bin/activate
```

#### 🔵 On **Windows** (CMD)

```cmd
.venv\Scripts\activate.bat
```

#### 🔵 On **Windows** (PowerShell)

```powershell
.venv\Scripts\Activate.ps1
```

### 3. Install dependencies

```bash
pip install -r requirements.txt
```

### 4. Configure environment variables

Create a `.env` file with your MongoDB connection details. For example:

```env
MONGODB_URI=mongodb://localhost:27017
MONGODB_DBNAME=cinewave
```

> [!NOTE]  
> You can copy and modify from a `.env.example` if provided.

### 5. Start the server

#### 🔧 Development Server

```bash
fastapi dev main.py
```

#### 🚀 Production Server

```bash
fastapi run main.py
```

> [!IMPORTANT]
> If port `8000` is already in use by another application, you can specify an alternative port using the `--port` flag.
> See the examples below:
>
> ```bash
> # 🔧 Development Server
> fastapi dev main.py --port 5000
> ```
>
> ```bash
> # 🚀 Production Server
> fastapi run main.py --port 5000
> ```

### 6. Access the API

Visit: [http://localhost:8000/docs](http://localhost:8000/docs)
This opens the interactive **Swagger UI** for testing endpoints.

## 📝 License

This project is licensed under the [MIT License](https://github.com/dileepadev/cinewave-demo-core-api/blob/main/LICENSE)
