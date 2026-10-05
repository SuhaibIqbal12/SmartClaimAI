'use strict';
const assert = require('node:assert/strict');
const {makePatch, reviewValue, statusLabel, storageLabel} = require('../live_demo/portal.js');
const cases = [
 ['unconfirmed values remain empty', () => assert.equal(reviewValue('not specified'), '')],
 ['canonical corrected values remain visible', () => assert.equal(reviewValue('14:30'), '14:30')],
 ['only changed review fields are sent', () => assert.deepEqual(makePatch({loss_location:' Hall ',date_of_loss:'2026-09-17'}, {loss_location:'Hall',date_of_loss:'not specified'},4),{version:4,date_of_loss:'2026-09-17'})],
 ['immutable identity is never sent', () => assert.deepEqual(makePatch({policy_number:'OTHER',role:'admin'}, {},3),{version:3})],
 ['safety confirmation is explicit', () => assert.deepEqual(makePatch({safety_status:'safe'}, {},0),{version:0,safety_status:'safe'})],
 ['blank form values do not erase canonical facts', () => assert.deepEqual(makePatch({loss_location:''},{loss_location:'Hall'},2),{version:2})],
 ['saved wording requires durable acknowledgement', () => assert.match(storageLabel({durably_saved:false}),/not been confirmed saved/)],
 ['durable saving never implies submission', () => assert.match(storageLabel({durably_saved:true}),/not insurer submission/)],
 ['status wording is readable', () => assert.equal(statusLabel('ready_for_review'),'ready for review')],
];
for (const [name,run] of cases) {run(); console.log('PASS '+name);}
console.log(`${cases.length} portal regression tests passed; 0 failed`);
