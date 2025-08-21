from flask import Flask, jsonify
import requests

app = Flask(__name__)

API_TOKEN = 'cSUVZJLV16nsrDPRKXlJdrKI'

@app.route('/daglo-stt-result', methods=['GET'])
def get_stt_result():
    rid = '--hmpxYkmI-iH-PrU0ALM'  # 받은 RID
    url = f'https://apis.daglo.ai/stt/v1/async/transcripts/{rid}'
    headers = {
        'Authorization': f'Bearer {API_TOKEN}'
    }

    try:
        response = requests.get(url, headers=headers)
        response.raise_for_status()
        return jsonify(response.json())
    except Exception as e:
        return jsonify({'error': str(e)})

if __name__ == '__main__':
    app.run(debug=True)
