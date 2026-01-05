import os
import json
import time
import requests
import urllib3
from flask import Flask, request, jsonify, send_from_directory, redirect, Response

# Suppress SSL warnings
urllib3.disable_warnings(urllib3.exceptions.InsecureRequestWarning)

app = Flask(__name__)

# --- Configuration ---
MOVIES_DIR = os.path.abspath("movies")
USERS_DB = 'users.json'
EXTERNAL_PLAYLIST = 'playlist.m3u' # Optional: Local M3U file with remote links
EXTERNAL_SERVER_CONF = 'external_server.json'
HOST_URL = "http://127.0.0.1:5000" # Will be updated dynamically if possible

# --- Helper Functions ---
def load_users():
    if not os.path.exists(USERS_DB):
        return {}
    with open(USERS_DB, 'r') as f:
        return json.load(f).get('users', {})

def get_external_conf():
    if not os.path.exists(EXTERNAL_SERVER_CONF):
        return None
    try:
        with open(EXTERNAL_SERVER_CONF, 'r') as f:
            return json.load(f)
    except:
        return None

def authenticate(username, password):
    users = load_users()
    user = users.get(username)
    if not user:
        return None
    
    if user.get('password') != password:
        return None
    
    # Check expiration
    if user.get('exp_date', 0) < time.time():
        return "expired"
        
    return user

# -- External API Helpers --
def fetch_external(action, conf):
    url = f"{conf['url']}/player_api.php?username={conf['username']}&password={conf['password']}&action={action}"
    try:
        # verify=False is crucial for some IPTV providers with bad certs
        resp = requests.get(url, timeout=15, verify=False)
        return resp.json()
    except Exception as e:
        print(f"[Error] Fetching external {action}: {e}")
        return []

def scan_movies():
    streams = []
    
    # 1. Local Files
    if not os.path.exists(MOVIES_DIR):
        os.makedirs(MOVIES_DIR)
        
    stream_id = 10000
    for filename in os.listdir(MOVIES_DIR):
        if filename.lower().endswith(('.mp4', '.mkv', '.avi', '.mov')):
            streams.append({
                "num": stream_id,
                "name": filename,
                "stream_type": "movie",
                "stream_id": stream_id,
                "stream_icon": "",
                "rating": "",
                "added": "1700000000",
                "category_id": "1", # Default "Local Movies" category
                "container_extension": filename.split('.')[-1],
                "direct_source": ""
            })
            stream_id += 1
            
    # 2. Remote M3U (Simplified)
    if os.path.exists(EXTERNAL_PLAYLIST):
        try:
            with open(EXTERNAL_PLAYLIST, 'r', encoding='utf-8') as f:
                lines = f.readlines()
                name = "Unknown"
                for line in lines:
                    line = line.strip()
                    if line.startswith("#EXTINF"):
                        parts = line.split(',')
                        if len(parts) > 1:
                            name = parts[-1]
                    elif line and not line.startswith("#"):
                        streams.append({
                            "num": stream_id,
                            "name": f"[REMOTE] {name}",
                            "stream_type": "movie",
                            "stream_id": stream_id,
                            "stream_icon": "",
                            "rating": "",
                            "added": "1700000000",
                            "category_id": "2",
                            "container_extension": "mp4",
                            "direct_source": line
                        })
                        stream_id += 1
                        name = "Unknown"
        except:
            pass

    # 3. External Server VODs
    conf = get_external_conf()
    if conf:
        ext_vods = fetch_external('get_vod_streams', conf)
        # We pass them through, just modifying the stream_id if needed, but for now we keep them.
        # However, we need to handle playback URL.
        # Xtream players usually construct URL as: /movie/user/pass/id.ext
        # We will intercept that.
        streams.extend(ext_vods)

    return streams

def get_stream_by_id(target_id):
    # This is inefficient for large lists, mainly for local/m3u lookup
    # For external, we might guess it's external if not found locally
    streams = scan_movies()
    for s in streams:
        if str(s['stream_id']) == str(target_id):
            return s
    return None

# --- Routes ---

@app.route('/player_api.php', methods=['GET', 'POST'])
def player_api():
    username = request.args.get('username')
    password = request.args.get('password')
    action = request.args.get('action')
    
    user_data = authenticate(username, password)
    
    if not user_data:
        return jsonify({"user_info": {"auth": 0}, "server_info": {"server_protocol": "http"}})
    
    if user_data == "expired":
         return jsonify({"user_info": {"auth": 0, "status": "Expired"}, "server_info": {}})

    # Info for successful auth
    user_info = {
        "user_info": {
            "username": username,
            "password": password,
            "message": "Mini Xtream Proxy",
            "auth": 1,
            "status": "Active",
            "exp_date": user_data.get('exp_date'),
            "is_trial": "0",
            "active_cons": "0",
            "created_at": "1700000000",
            "max_connections": str(user_data.get('max_connections', 1)),
            "allowed_output_formats": ["m3u8", "ts", "rtmp"]
        },
        "server_info": {
            "url": HOST_URL,
            "port": "5000",
            "https_port": "5000",
            "server_protocol": "http",
            "rtmp_port": "8880",
            "timezone": "Africa/Cairo",
            "timestamp_now": int(time.time()),
            "time_now": time.strftime("%Y-%m-%d %H:%M:%S", time.localtime())
        }
    }

    if action == 'authenticate' or not action:
        return jsonify(user_info)
    
    conf = get_external_conf()

    # --- Categories ---
    if action == 'get_live_categories':
        cats = []
        if conf: cats.extend(fetch_external('get_live_categories', conf))
        return jsonify(cats)
    
    elif action == 'get_vod_categories':
        cats = [
            {"category_id": "1", "category_name": "Local Movies", "parent_id": 0},
            {"category_id": "2", "category_name": "Remote Streams", "parent_id": 0}
        ]
        if conf: cats.extend(fetch_external('get_vod_categories', conf))
        return jsonify(cats)
    
    elif action == 'get_series_categories':
        cats = []
        if conf: cats.extend(fetch_external('get_series_categories', conf))
        return jsonify(cats)

    # --- Streams ---
    elif action == 'get_live_streams':
        streams = []
        if conf: streams.extend(fetch_external('get_live_streams', conf))
        return jsonify(streams)
        
    elif action == 'get_vod_streams':
        return jsonify(scan_movies())
    
    elif action == 'get_series':
        series = []
        if conf: series.extend(fetch_external('get_series', conf))
        return jsonify(series)

    elif action == 'get_series_info':
        # Xtream sends series_id parameter
        series_id = request.args.get('series_id')
        if not series_id: return jsonify({})
        
        # We need to construct the external request carefully
        # External: /player_api.php?action=get_series_info&series_id=...
        url = f"{conf['url']}/player_api.php?username={conf['username']}&password={conf['password']}&action=get_series_info&series_id={series_id}"
        try:
             resp = requests.get(url, timeout=15, verify=False)
             return jsonify(resp.json())
        except:
             return jsonify({})

    return jsonify([])

# --- Playback Redirects ---

@app.route('/movie/<username>/<password>/<int:stream_id>.<ext>')
def stream_vod(username, password, stream_id, ext):
    if not authenticate(username, password): return "Unauthorized", 401
    
    # Check local/m3u first
    stream = get_stream_by_id(stream_id)
    if stream:
        if stream.get('direct_source'): return redirect(stream['direct_source'])
        if stream.get('stream_type') == 'movie' and not stream.get('direct_source') and 'container_extension' in stream:
             # It's a local file
             return send_from_directory(MOVIES_DIR, stream['name'])

    # If not local, assume external proxy
    conf = get_external_conf()
    if conf:
        # Redirect to external server
        ext_url = f"{conf['url']}/movie/{conf['username']}/{conf['password']}/{stream_id}.{ext}"
        return redirect(ext_url)
    
    return "Stream not found", 404

@app.route('/live/<username>/<password>/<stream_id>.ts')
def stream_live(username, password, stream_id):
    if not authenticate(username, password): return "Unauthorized", 401
    conf = get_external_conf()
    if conf:
        ext_url = f"{conf['url']}/live/{conf['username']}/{conf['password']}/{stream_id}.ts"
        return redirect(ext_url)
    return "Stream not found", 404

@app.route('/series/<username>/<password>/<int:stream_id>.<ext>')
def stream_series(username, password, stream_id, ext):
    if not authenticate(username, password): return "Unauthorized", 401
    conf = get_external_conf()
    if conf:
        ext_url = f"{conf['url']}/series/{conf['username']}/{conf['password']}/{stream_id}.{ext}"
        return redirect(ext_url)
    return "Stream not found", 404

@app.route('/')
def index():
    return "Mini Xtream Server & Proxy is Running!"

if __name__ == '__main__':
    # Cloud providers use the PORT environment variable
    port = int(os.environ.get('PORT', 5000))
    app.run(host='0.0.0.0', port=port, debug=False)
