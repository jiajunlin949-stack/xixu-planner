const cases = require('./cases.json');
const { tools } = require('../../shared/tool-schemas.json');
const { assistantModelMessages } = require('../../xixu-harmony/web/modules/model-messages.js');

module.exports = function ({ vars }) {
  const item = cases[vars.caseId];
  const refs = item.sources.map(([title, text], index) => ({
    id: 'fixture-' + index, recordType: 'note', title, text
  }));
  const definitions = tools.map(({ name, description, inputSchema }) => ({ name, description, inputSchema }));
  return JSON.stringify(assistantModelMessages({
    query: item.query, history: item.history || [], refs
  }, definitions, '2026-12-01', 0));
};
