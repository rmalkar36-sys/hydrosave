from flask import Flask, request, jsonify

app = Flask(__name__)

latest_reading = {}   # temporary storage; MySQL comes in Step 3

@app.route("/api/health")
def health():
    return jsonify({"status": "HydroSave backend is running"})

@app.route("/api/readings", methods=["POST"])
def receive_reading():
    global latest_reading
    latest_reading = request.get_json()
    print("Received:", latest_reading)
    return jsonify({"saved": True}), 201

@app.route("/api/readings/latest")
def get_latest():
    return jsonify(latest_reading)

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000, debug=True)