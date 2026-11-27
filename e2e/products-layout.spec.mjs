import { appearances, setAppearance } from "./appearance-helpers.mjs";
import { test, expect } from '@playwright/test';
test('Productos: acciones estables y vistas compartidas', async ({page,request})=>{
 const org=`org_e2e_products_${Date.now()}_a`;
 await request.post('http://127.0.0.1:8019/products',{headers:{Authorization:`Bearer e2e:${org}:admin`},data:{barcode:'9912345678',name:'Prueba barra',price:'100.00'}});
 await page.addInitScript(org=>sessionStorage.setItem('e2e-identity',JSON.stringify({org,role:'admin'})),org);
 await page.route(/^https:\/\//,r=>r.abort());await page.goto('/');
 for(const width of [1480,1280,1051,900,600,375,320]) {
  await page.setViewportSize({width,height:1000});
  const boxes=()=>page.locator('.print-fixed-actions').evaluate(el=>{const r=el.getBoundingClientRect();return [r.x,r.y,r.width]});
  await expect(page.getByRole('checkbox',{name:'Seleccionar Prueba barra',exact:true})).toBeVisible();
  await page.evaluate(()=>scrollTo(0,0));
  const before=await boxes();
  await page.getByRole('checkbox',{name:'Seleccionar Prueba barra',exact:true}).check();
  await page.evaluate(()=>scrollTo(0,0));expect(await boxes()).toEqual(before);
  if (width >= 1051) {
   const rows = await page.locator('.print-actions button').evaluateAll(buttons => buttons.map(button => button.getBoundingClientRect().y));
   expect(new Set(rows).size).toBe(1);
  }
  await page.locator('.print-fixed-actions button').first().click();
  await page.evaluate(()=>scrollTo(0,0));expect(await boxes()).toEqual(before);
  await page.locator('.selection-actions button').last().click();await page.evaluate(()=>scrollTo(0,0));
  for(const appearance of appearances) {await setAppearance(page, appearance);expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);}
 }
 for(const name of ['Faltantes','Equipo']) {await page.getByRole('navigation',{name:'Navegaci\u00f3n principal'}).getByRole('button',{name,exact:true}).click();expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);}
});
