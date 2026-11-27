import test from 'node:test';
import assert from 'node:assert/strict';
import { addOffer, normalizeQueue, ticketCount, sheetCount, offerQueueKey, readOfferQueue } from '../src/utils/offerQueue.ts';
const item = { product_id: 1, name: 'Yerba', promo_text: '2x1', copies: 1 };
test('ofertas fusionan producto y texto sin mutar la cola original',()=>{
 const original=[item];const queue=addOffer(original,{...item,promo_text:' 2x1 ',copies:2});
 assert.equal(queue.length,1);assert.equal(queue[0].copies,3);assert.equal(original[0].copies,1);
 assert.equal(addOffer(queue,{...item,promo_text:'3x2'}).length,2);
 assert.equal(addOffer(queue,{...item,product_id:2}).length,2);
});
test('tickets, hojas y limites incluyen la suma fusionada',()=>{
 const queue=addOffer([item],{...item,product_id:2,copies:4});
 assert.equal(ticketCount(queue),5);assert.equal(sheetCount(queue),2);assert.equal(sheetCount([]),0);
 assert.throws(()=>addOffer([{...item,copies:1000}],item));
 for(const changes of [{copies:0},{copies:1.5},{promo_text:' '},{promo_text:'a'.repeat(501)}])assert.throws(()=>normalizeQueue([{...item,...changes}]));
 assert.throws(()=>normalizeQueue(Array.from({length:101},(_,i)=>({...item,product_id:i+1}))));
});
test('persistencia separa organizaciones y rechaza datos corruptos sin borrarlos',()=>{
 const data=new Map([[offerQueueKey('A'),JSON.stringify([item])]]);const storage={getItem:key=>data.get(key)??null};
 assert.deepEqual(readOfferQueue(storage,'A'),[item]);assert.deepEqual(readOfferQueue(storage,'B'),[]);
 assert.throws(()=>offerQueueKey(''));data.set(offerQueueKey('A'),'no json');assert.throws(()=>readOfferQueue(storage,'A'));assert.equal(storage.getItem(offerQueueKey('A')),'no json');
});
