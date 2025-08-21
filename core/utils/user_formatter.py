# core/utils/user_formatter.py

def format_user(user):
    # 각 필드가 None일 경우를 대비해 기본값 "" 지정
    birth = user.get("birthday") or ""        # ex: "19910916"
    birth_type = user.get("lunarSolar") or "" # ex: "1", "2"
    am_pm = user.get("ampm") or ""            # ex: "A", "P"
    hour_birth = user.get("hourBirth") or ""
    minute_birth = user.get("minuteBirth") or ""
    gender = user.get("gender") or ""         # "M", "F"
    name = user.get("realName") or ""
    blood_type = user.get("bloodType") or ""

    # 필수 항목 검증
    if not birth or len(birth) != 8:
        return "생년월일 정보 없음"  # 혹은 return None, 필요에 따라

    result_birth = f"{birth[:4]}-{birth[4:6]}-{birth[6:]}"
    birth_type_result = "양력" if birth_type == "1" else "음력" if birth_type == "2" else "정보 없음"
    am_pm_result = "오전" if am_pm == "A" else "오후" if am_pm == "P" else "정보 없음"
    gender_result = "남성" if gender == "M" else "여성" if gender == "F" else "정보 없음"

    birth_time_text = f"{am_pm_result} {hour_birth}시 {minute_birth}분"

    return (
        f"생년월일: {result_birth}\n"
        f"양력/음력: {birth_type_result}\n"
        f"태어난 시각: {birth_time_text}\n"
        f"성별: {gender_result}\n"
        f"이름: {name or '정보 없음'}\n"
        f"혈액형: {blood_type or '정보 없음'}"
    )