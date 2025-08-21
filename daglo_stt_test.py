from flask import Flask, jsonify
import requests

app = Flask(__name__)

@app.route('/daglo-stt', methods=['POST'])
def daglo_stt():
    url = 'https://apis.daglo.ai/stt/v1/async/transcripts'
    headers = {
        'Content-Type': 'application/json',
        'Authorization': 'Bearer cSUVZJLV16nsrDPRKXlJdrKI'  # 토큰 넣기
    }
    data = {
        "audio": {
            "source": {
                "url": "https://storage.googleapis.com/bkt-actionpower-examples/audio/actionpower_hello.wav"
            }
        }
    }

    try:
        response = requests.post(url, headers=headers, json=data)
        response.raise_for_status()
        return jsonify(response.json())
    except Exception as e:
        return jsonify({"error": str(e)})

if __name__ == '__main__':
    app.run(debug=True)
