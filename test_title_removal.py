#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
제목 제거 로직 테스트 스크립트
"""

import re

def remove_title_from_content(title: str, content: str) -> str:
    """
    본문에서 제목 부분을 제거하되 문맥을 유지
    """
    if not title or not content or len(title) < 5:
        return content
    
    # 제목을 여러 부분으로 분리
    title_parts = []
    
    # 1. 언론사명 제거된 제목
    clean_title = title
    if " - " in title:
        clean_title = title.split(" - ")[0].strip()
        title_parts.append(clean_title)
    else:
        title_parts.append(clean_title)
    
    # 2. 제목을 문장 단위로 분리
    sentences = re.split(r'[.!?]', clean_title)
    for sentence in sentences:
        sentence = sentence.strip()
        if len(sentence) > 5:  # 너무 짧은 문장은 제외
            title_parts.append(sentence)
    
    # 3. 제목을 단어 단위로 분리 (긴 단어들만)
    words = clean_title.split()
    for word in words:
        if len(word) > 8:  # 8글자 이상의 긴 단어만
            title_parts.append(word)
    
    # 중복 제거 및 정렬 (긴 것부터)
    title_parts = list(set(title_parts))
    title_parts.sort(key=len, reverse=True)
    
    print(f"제거할 제목 부분들: {title_parts}")
    
    # 본문에서 제목 부분들을 제거
    cleaned_content = content
    
    for part in title_parts:
        if part in cleaned_content:
            # 제목 부분을 제거하되, 문맥을 유지
            # 문장 시작이나 끝에 있는 경우만 제거
            patterns = [
                f"^{part}\\s*[.!?]?",  # 문장 시작
                f"\\s+{part}\\s*[.!?]?",  # 문장 중간
                f"\\s+{part}$",  # 문장 끝
            ]
            
            for pattern in patterns:
                cleaned_content = re.sub(pattern, " ", cleaned_content, flags=re.MULTILINE)
    
    # 연속된 공백 정리
    cleaned_content = re.sub(r'\s+', ' ', cleaned_content).strip()
    
    # 제거 후 내용이 너무 짧아지지 않았는지 확인
    if len(cleaned_content) > len(content) * 0.6:  # 60% 이상 유지
        return cleaned_content
    
    return content

def test_title_removal():
    """테스트 케이스들"""
    
    test_cases = [
        {
            "title": "엔비디아, 자체 HBM메모리 베이스다이 설계 추진. SK하이닉스에 타격 - 엠투데이",
            "content": "엔비디아, 자체 HBM메모리 베이스다이 설계 추진. SK하이닉스에 타격 엠투데이 엔비디아가 자체 HBM메모리 베이스다이를 설계하고 있다는 소식이 전해졌습니다. 이는 SK하이닉스에 타격을 줄 수 있는 상황입니다."
        },
        {
            "title": "최태원, SK하이닉스 성과급 갈등에…\"5000% 받는다고 행복 아냐\" - 이슈밸리",
            "content": "최태원, SK하이닉스 성과급 갈등에…\"5000% 받는다고 행복 아냐\" 이슈밸리 SK하이닉스의 성과급 갈등이 계속되고 있습니다. 최태원 회장은 5000%를 받는다고 해서 행복해지는 것은 아니라고 말했습니다."
        },
        {
            "title": "삼성전자 HBM4 엔비디아 납품 직행…\"SK하이닉스 격차 연내 추격\" - MSN",
            "content": "삼성전자 HBM4 엔비디아 납품 직행…\"SK하이닉스 격차 연내 추격\" MSN 삼성전자가 HBM4를 엔비디아에 직접 납품하고 있습니다. SK하이닉스와의 격차를 연내에 추격할 것으로 예상됩니다."
        }
    ]
    
    for i, test_case in enumerate(test_cases, 1):
        print(f"\n=== 테스트 케이스 {i} ===")
        print(f"제목: {test_case['title']}")
        print(f"원본 내용: {test_case['content']}")
        
        cleaned = remove_title_from_content(test_case['title'], test_case['content'])
        print(f"정리된 내용: {cleaned}")
        
        # 길이 비교
        original_len = len(test_case['content'])
        cleaned_len = len(cleaned)
        print(f"원본 길이: {original_len}, 정리 후 길이: {cleaned_len}")
        print(f"길이 변화: {((cleaned_len - original_len) / original_len * 100):.1f}%")

if __name__ == "__main__":
    test_title_removal()
