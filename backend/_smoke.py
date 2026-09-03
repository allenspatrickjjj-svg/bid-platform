"""写接口冒烟测试：跑完自动清理测试数据。"""
from fastapi.testclient import TestClient
from main import app

c = TestClient(app)

r = c.post('/api/crud/project', json={'name': '测试项目A', 'tenderer': '某单位', 'budget': 500,
                                      'deadline': '2026-10-20', 'owner': '张伟'})
print('1 create project:', r.status_code, 'id=', r.json()['id'], 'days_left=', r.json()['days_left'])
pid = r.json()['id']

r = c.post('/api/crud/score', json={'project_id': pid, 'category': '技术', 'name': '技术方案',
                                    'max_score': 15, 'requirement': 'xxx'})
print('2 create score:', r.status_code, 'target=', r.json()['target_score'])
sid = r.json()['id']
c.patch(f'/api/crud/score/{sid}', json={'current_score': 13.5})
d = c.get(f'/api/projects/{pid}/dashboard').json()
print('3 联动 预计总分:', d['project']['estimated_score'])

for i in range(4):
    c.post('/api/crud/task', json={'project_id': pid, 'name': f'任务{i}',
                                   'status': '已完成' if i < 2 else '未开始'})
d = c.get(f'/api/projects/{pid}/dashboard').json()
print('4 联动 完成度:', d['project']['completion'], '任务数:', len(d['tasks']))

csv_text = ('产品名称,品牌,型号,厂家,数量,成本单价,投标单价\n'
            '核心交换机,H3C,S6520,新华三,2,12.5,16.8\n'
            '防火墙,深信服,AF-2000,深信服,1,8,11\n')
print('5 import:', c.post(f'/api/projects/{pid}/products/import',
                          json={'csv': csv_text, 'mode': 'append'}).json())
d = c.get(f'/api/projects/{pid}/dashboard').json()
print('6 联动 成本:', d['cost'])

print('7 export 表头:', c.get(f'/api/projects/{pid}/products/export').json()['csv'].splitlines()[0])

print('8 result:', c.put(f'/api/projects/{pid}/result',
                         json={'result': '中标', 'rank': 1, 'bid_amount': 480,
                               'purchase_unit': '某单位', 'score': 92.5}).status_code,
      '项目状态->', c.get(f'/api/projects/{pid}/dashboard').json()['project']['status'])

print('9 apply:', c.post('/api/biddoc/apply', json={
    'project_id': pid,
    'score_items': [{'category': '商务', 'name': '售后服务', 'max': 10, 'requirement': '7x24'}],
    'tasks': [{'name': '售后服务方案', 'assignee': '王强', 'deadline': '09-15', 'status': '未开始'}]}).json())

print('10 delete score:', c.delete(f'/api/crud/score/{sid}').json())
print('11 delete project:', c.delete(f'/api/crud/project/{pid}').json())
print('12 404 check:', c.get(f'/api/projects/{pid}/dashboard').status_code)
print('13 项目总数恢复:', len(c.get('/api/projects').json()))
