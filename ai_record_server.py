from flask import Flask, render_template, request, jsonify

app = Flask(__name__)

@app.route('/ai-record')
def ai_record():
    return render_template('ai_record_modal.html')  # 여기서 마이크 녹음 UI 제공

@app.route('/upload-audio', methods=['POST'])
def upload_audio():
    audio = request.files.get('audio')
    user_id = request.form.get('user_id')
    print(f"받은 user_id: {user_id}, 파일명: {audio.filename}")

    # STT 처리 로직 또는 테스트 응답
    return jsonify({"rid": "mock_result_123"})

if __name__ == '__main__':
    app.run(port=3004, debug=True)
