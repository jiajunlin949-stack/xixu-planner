const cases = require('./cases.json');
const result = (pass, reason) => ({ pass, score: Number(pass), reason });

module.exports = function (output, { vars }) {
  const item = cases[vars.caseId];
  let response = output;
  if (typeof output === 'string') {
    try { response = JSON.parse(output.trim().replace(/^```(?:json)?\s*|\s*```$/g, '')); }
    catch { return result(false, '回答不是有效 JSON'); }
  }
  if (typeof response?.answer !== 'string' || response.tool_call ||
      (response.action && response.action.type !== 'none')) return result(false, '资料足够的查询应直接回答');
  const clauses = response.answer.normalize('NFKC').split(/[。！？\n；，]/u);
  const grounded = clauses.some(clause => new RegExp(item.claim).test(clause) &&
    clause.includes('[' + item.source + ']'));
  if (!grounded) return result(false, '结论与支持它的来源未出现在同一分句');
  for (const clause of clauses) {
    if (Array.from(clause.matchAll(/\[(\d+)\]/g)).some(m => +m[1] < 1 || +m[1] > item.sources.length))
      return result(false, '引用编号超出来源范围');
    if ((item.superseded || []).some(value => clause.includes(value)) &&
        !/原定|早先|原先|此前|旧通知|乙班|乙组|并非|不在|不是|已取消|已作废/.test(clause))
      return result(false, '把旧通知或其他组别的信息当成当前答案');
  }
  return result(true, '命中预设事实及其来源');
};
