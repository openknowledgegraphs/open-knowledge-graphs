const fs = require('fs'), assert = require('assert');
const source = fs.readFileSync('site/app.js','utf8');
const functions = source.slice(source.indexOf('  function normalizeVocabularyOptions'), source.indexOf('  function configureResourceTypes'));
global.document={createElement:()=>({})};
eval(functions+'\nglobal.normalize=normalizeVocabularyOptions;global.render=renderFilterOptions;');
const base='https://openknowledgegraphs.com/ontology#';
const choices=normalize([{id:'life-sciences-healthcare',label:'Life Sciences & Healthcare',iri:base+'LifeSciencesHealthcare',groupingOnly:true},{id:'life-sciences',label:'Life Sciences',iri:base+'LifeSciences'},{id:'healthcare',label:'Healthcare',iri:base+'Healthcare'}]);
assert(choices.some(x=>x.id==='life-sciences-healthcare')); // historical filter remains recognized
const select={children:[],replaceChildren(){this.children=[]},appendChild(x){this.children.push(x)}};
render(select,choices,'All categories');
assert.deepEqual(select.children.map(x=>x.textContent),['All categories','Life Sciences','Healthcare']);
require(process.cwd()+'/site/shared-tags.js');
const index=OKGTags.termIndex({terms:[{id:base+'LifeSciencesHealthcare',dimension:'domains',groupingOnly:true},{id:base+'LifeSciences',dimension:'domains',broader:[base+'LifeSciencesHealthcare']},{id:base+'Healthcare',dimension:'domains',broader:[base+'LifeSciencesHealthcare']}]});
for(const child of ['LifeSciences','Healthcare']) assert(OKGTags.matches({sharedTags:{domains:[{id:base+child}]}},{domains:[base+'LifeSciencesHealthcare']},index));
assert(!OKGTags.matches({sharedTags:{domains:[{id:base+'LifeSciences'}]}},{domains:[base+'Healthcare']},index));
console.log('Hidden grouping category, old parent filter, and distinct child filters pass.');
