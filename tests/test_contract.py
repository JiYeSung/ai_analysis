import json


def test_contract_company_issues_schema():
    with open('contracts/ui_contract.json', 'r', encoding='utf-8') as rf:
        spec = json.load(rf)
    ep = spec['endpoints']['/business-strategy/company-issues']
    assert ep['method'] == 'POST'
    assert set(ep['response_keys']) == {"success", "data", "raw_response", "timestamp"}
    assert set(ep['data_keys']) == {"summary", "issues", "integrated_summary", "market_trends", "recommended_actions", "performance_metrics"}


def test_contract_chatbot_schema():
    with open('contracts/ui_contract.json', 'r', encoding='utf-8') as rf:
        spec = json.load(rf)
    ep = spec['endpoints']['/business-strategy/chatbot']
    assert ep['method'] == 'POST'
    assert set(ep['response_keys']) == {"success", "data", "raw_response", "timestamp"}
    assert set(ep['data_keys']) == {"answer", "key_points", "recommendations", "performance_metrics"}


