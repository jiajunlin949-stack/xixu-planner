const assert = require('node:assert/strict');
const grade = require('./grade.js');
const prompt = require('./prompt.js');
const cases = require('./cases.json');
const answers = {
  'date-change': '原定12月10日[1]，现定于12月17日[2]。',
  venue: '甲组在松柏厅[1]。',
  'query-only': '待交的是读书札记[2]。',
  insufficient: '甲班教室尚未确定[1]。'
};
for (const [caseId, item] of Object.entries(cases)) {
  const context = { vars: { caseId } };
  const messages = JSON.parse(prompt(context));
  const payload = JSON.parse(messages.at(-1).content);
  assert.equal(payload.question, item.query);
  assert.deepEqual(messages.slice(1, -1), item.history || []);
  assert.equal(payload.sources[item.source - 1].index, item.source);
  const answer = answers[caseId];
  assert.ok(grade({answer}, context).pass);
  assert.ok(!grade({answer, tool_call:{name:'create_todo'}}, context).pass);
  assert.ok(!grade({answer:answer.replace('[' + item.source + ']', '[9]')}, context).pass);
}
const context = {vars:{caseId:'date-change'}};
assert.ok(!grade({answer:'12月17日。其他事情[2]。'}, context).pass);
assert.ok(!grade({answer:'12月17日[2]。最后是12月10日。'}, context).pass);
console.log('通过 4 个合成场景的提示构造与评分器正反例。');
