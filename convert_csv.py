# import csv
# import json
# import re
# import ast

# source_csv = "examples_en.csv"
# target_csv = "fixed_examples_en.csv"

# def remove_trailing_commas(s):
#     return re.sub(r',\s*(\]|\})', r'\1', s)

# def fix_json_format(json_str):
#     # BOM 제거 + 앞뒤 공백 제거
#     json_str = json_str.lstrip('\ufeff').strip()

#     # 이중 인용부호 → 단일로 변환 (CSV 내 "" 처리)
#     json_str = json_str.replace('""', '"')

#     # 특수 따옴표 → 일반 따옴표
#     json_str = json_str.replace("“", '"').replace("”", '"')
#     json_str = json_str.replace("‘", "'").replace("’", "'")

#     # 줄바꿈 제거
#     json_str = json_str.replace("\r", " ").replace("\n", " ")

#     # 트레일링 쉼표 제거
#     json_str = remove_trailing_commas(json_str)

#     # 첫 번째 시도: JSON
#     try:
#         return json.loads(json_str)
#     except Exception:
#         pass

#     # 두 번째 시도: ast.literal_eval → JSON 변환
#     try:
#         py_obj = ast.literal_eval(json_str)
#         return py_obj
#     except Exception:
#         pass

#     # 세 번째 시도: 큰따옴표 → 작은따옴표
#     try:
#         alt_str = json_str.replace("'", '"')
#         return json.loads(alt_str)
#     except Exception as e:
#         print("⚠️ 최종 실패 → fallback 처리:")
#         print("⛔ 원본 일부:", json_str[:300])
#         return None

# with open(source_csv, "r", encoding="utf-8") as infile, \
#      open(target_csv, "w", newline="", encoding="utf-8") as outfile:

#     reader = csv.DictReader(infile)
#     fieldnames = reader.fieldnames
#     writer = csv.DictWriter(outfile, fieldnames=fieldnames, quoting=csv.QUOTE_ALL)
#     writer.writeheader()

#     for row in reader:
#         raw_output = row["output"]
#         fixed_json = fix_json_format(raw_output)

#         if fixed_json is not None:
#             row["output"] = json.dumps(fixed_json, ensure_ascii=False)
#         else:
#             # fallback: 그냥 줄바꿈 제거해서 텍스트로 저장
#             row["output"] = raw_output.replace("\n", " ").replace("\r", " ")

#         writer.writerow(row)
import json

def parse_double_encoded_json(data_str):
    try:
        # 1. 먼저 문자열 안의 escape 문자 해제
        once_decoded = json.loads(data_str)  # 문자열 → JSON 문자열 (리터럴)
        # 2. 그 다음 실제 JSON 객체로 파싱
        return json.loads(once_decoded)
    except Exception as e:
        print("❌ 실패:", e)
        print("⛔ 원본 일부:", data_str[:300])
        return None

# 사용 예시
data = "[\n  {\n    ""제목"": ""Christianity is the Gospel"",\n    ""섹션"": [\n      {\n        ""제목"": ""For His Name's Sake"",\n        ""내용"": [\n          ""Through Genesis 14:3, we can grasp the core message of the Gospel."",\n          ""In Tim Keller's books *The Reason for God* and *Counterfeit Gods*, he emphasizes that Christianity is not a religion but the Gospel."",\n          ""A key trait of religion is that it starts from humans, creating gods out of personal need—Christianity is distinct in that regard."",\n          ""The human heart is idolatrous, constantly creating idols through greed, lust, impurity, and evil desires."",\n          ""The passage reveals that God restores my soul and leads me in paths of righteousness.""\n        ]\n      },\n      {\n        ""제목"": ""The Danger of Lifelong Desires"",\n        ""내용"": [\n          ""Reflecting on the phrase 'for His name's sake' reminds us that desperate personal desires can actually threaten one's spiritual life."",\n          ""As an example, in a drama, when the main character expresses a desperate wish, other gods appear offering help—this illustrates misplaced faith."",\n          ""The presence of 'for His name's sake' in the scripture points to the Gospel's essence and calls for Christianity to remain Gospel-centered."",\n          ""It is important to recognize that Christianity is becoming increasingly ritualistic, moving away from its Gospel core."",\n          ""We must proclaim and practice the Gospel that includes 'for His name's sake' as its foundation in our spiritual lives.""\n        ]\n      },\n      {\n        ""제목"": ""Essential Understanding of Christianity"",\n        ""내용"": [\n          ""If we fail to preach the Gospel that includes 'for His name's sake,' it's no different from following Buddhism."",\n          ""The pastor shares that when meeting former churchgoers, many left due to unmet desperate desires."",\n          ""If those desires were not for God's name but purely personal, those believers became spiritually impoverished."",\n          ""The essence of Christianity is the Gospel, and our focus must remain on proclaiming it.""\n        ]\n      }\n    ]\n  },\n  {\n    ""제목"": ""Christianity is Not a Religion, but Grace"",\n    ""섹션"": [\n      {\n        ""제목"": ""Christianity is Good News"",\n        ""내용"": [\n          ""Romans 5:6 mentions that Jesus sacrificed Himself even at His weakest and most desperate moment."",\n          ""The professor emphasizes that even during his weakest times, the church bore the cross to save him."",\n          ""Christianity is not a religion but grace, and Christianity is good news."",\n          ""We must enjoy the grace that Christianity offers."",\n          ""We should deliver the grace of Christianity to both children and adults, and spread the gospel through them.""\n        ]\n      },\n      {\n        ""제목"": ""The Grace of Christianity"",\n        ""내용"": [\n          ""The grace of Christianity becomes a source of life when we are weak and in despair."",\n          ""Through the grace of Christianity, we can experience God's guidance."",\n          ""Just as the professor encountered Christianity in his 20s and changed, he now shares its grace during times of weakness."",\n          ""Through the grace Christianity provides, the professor delivers the gospel and seeks to lead young people to church."",\n          ""The professor aims to increase the youth ministry budget to support ministers who preach the gospel, encouraging young people to spread it through worship.""\n        ]\n      },\n      {\n        ""제목"": ""The Importance of Worship"",\n        ""내용"": [\n          ""The issue is not the absence of worship."",\n          ""Through worship, we must spread the gospel and convey Christian values and mindset to the world."",\n          ""Christian pastors should offer faith-based courses to youth to equip them with the strength to live rightly and teach them the Christian worldview."",\n          ""To revive college and youth ministries, worship must be restored and people brought back to church."",\n          ""We must share with adults that Christianity is not a religion but grace, so they too can experience and enjoy this grace.""\n        ]\n      }\n    ]\n  },\n  {\n    ""제목"": ""For His Name's Sake"",\n    ""섹션"": [\n      {\n        ""제목"": ""For His Name's Sake"",\n        ""내용"": [\n          ""The speaker shares a story about their dog Heerak and studying for the college entrance exam, emphasizing the importance of bringing joy to the dog."",\n          ""In our lives, we must find satisfaction in God's guidance and seek a higher level of divine leading."",\n          ""We should live our lives seeking God's guidance and strive for His glory."",\n          ""We must recognize that being led on the path of righteousness for His name’s sake is our mission."",\n          ""It is important to value the process of life and acknowledge God's involvement in it.""\n        ]\n      },\n      {\n        ""제목"": ""God Who Leads for His Name's Sake"",\n        ""내용"": [\n          ""It is explained why Moses, despite receiving the finest education in the palace, could not be used through violent means such as killing an Egyptian."",\n          ""The emphasis is on not merely looking left and right but being led by God for His name's sake."",\n          ""If we only look left and right, we will eventually fail; thus, we need God who leads for His name's sake."",\n          ""God’s guidance sets clear goals in our lives and leads us on the path of righteousness."",\n          ""Believing in Jesus is not just about living well, but about being led on the path of righteousness by God.""\n        ]\n      },\n      {\n        ""제목"": ""Restoring Life’s Dynamism and Vitality"",\n        ""내용"": [\n          ""To live for His name’s sake, we need the restoration of vitality and dynamism in life."",\n          ""The speaker hopes to become a believer who is guided by God and led on the path of righteousness."",\n          ""The speaker mentions personal situations such as physical exhaustion and sports injuries, emphasizing the need for God’s guidance for His name's sake."",\n          ""God’s guidance brings boundless strength to our lives."",\n          ""It is important to acknowledge one’s weakness and seek God’s guidance for His name’s sake.""\n        ]\n      }\n    ]\n  },\n  {\n    ""제목"": ""The Vitality of the Gospel"",\n    ""섹션"": [\n      {\n        ""제목"": ""The Need for Spiritual Renewal"",\n        ""내용"": [\n          ""It is important not to simply lose the passion of one's early 40s without the vitality of the Gospel, but to let it naturally fade through spiritual transformation."",\n          ""The power of the Gospel continues to grant us the life of the Lord even as we age."",\n          ""When preaching the Word, it is necessary to avoid delivering it indifferently or out of mere duty."",\n          ""Even if our bodies are tired and unresponsive, the life-giving power from the cross of the Lord enables us to keep going."",\n          ""Even in your 40s, effort is required to maintain faith in the Gospel and grow spiritually.""\n        ]\n      },\n      {\n        ""제목"": ""The Power and Grace of the Gospel"",\n        ""내용"": [\n          ""The power of the Gospel is revealed through our effort and faith."",\n          ""Over time, we mature from relying on the flesh to depending on the Gospel's strength."",\n          ""Sermons from Bundang Woori Church, with phrases like 'I will praise Your amazing love,' emphasize the power of the Gospel."",\n          ""Such phrases teach us how to maintain our Gospel-centered faith and how to deliver the Word."",\n          ""The power of the Gospel is given to us through the process of walking in faith.""\n        ]\n      },\n      {\n        ""제목"": ""The Power of the Gospel and Prayer"",\n        ""내용"": [\n          ""Through the awakening of their Catholic faith, the speaker realized the importance of the Gospel’s power and prayer."",\n          ""Prayer and grace must come not just from the lips, but from the heart."",\n          ""The speaker shares a story about a friend who requested prayer, despite discomfort with various church activities and atmospheres."",\n          ""The story of a friend who decided to leave the church serves as a reminder of the importance of prayer."",\n          ""Despite discomfort with church terminology and the worship environment, the speaker expresses gratitude for the prayer and grace received at church.""\n        ]\n      }\n    ]\n  },\n  {\n    ""제목"": ""The Eventfulness of Worship and the Gospel Perspective"",\n    ""섹션"": [\n      {\n        ""제목"": ""Spiritual Experience and Understanding Through Worship"",\n        ""내용"": [\n          ""Moved by the pastor's sermon."",\n          ""Gained insight from disappointing experiences at church."",\n          ""Encountered God through worship."",\n          ""Worship is part of the Gospel, and through it, the church fulfills its Gospel-centered role."",\n          ""An individual's church attendance signifies their Gospel-oriented role.""\n        ]\n      },\n      {\n        ""제목"": ""Recognizing the Connection Between Church and the Gospel"",\n        ""내용"": [\n          ""Those deciding to leave church are encouraged to understand the value of the Gospel as good news."",\n          ""Recognizing that the church is the center of the Gospel."",\n          ""The Gospel is the essence of the church, making it not merely religious but truly Gospel-centered."",\n          ""Experiencing the Gospel in real life, not just in theory, is essential."",\n          ""Understanding and recognizing the value and meaning of the Gospel through worship and praise.""\n        ]\n      },\n      {\n        ""제목"": ""Spreading the Gospel and Praising Through the Church"",\n        ""내용"": [\n          ""The church is the center of the Gospel and a channel to spread God’s grace."",\n          ""The church is where Gospel events are experienced, and this defines the essence of the Gospel."",\n          ""An individual's church attendance signifies their Gospel mission."",\n          ""It is important to share the grace received through church with others."",\n          ""Sharing the love and grace gained through worship with others is vital.""\n        ]\n      }\n    ]\n  }\n]"
parsed = parse_double_encoded_json(data)
if parsed:
    print("✅ 파싱 성공")
    print(json.dumps(parsed, indent=2, ensure_ascii=False))
