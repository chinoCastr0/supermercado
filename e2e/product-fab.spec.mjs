import { appearances, setAppearance } from "./appearance-helpers.mjs";
import { test, expect } from '@playwright/test';
for (const width of [320,375,760,761]) for (const role of ['admin','member']) {
 test(`Productos FAB ${width} ${role}`,async({page})=>{
  await page.setViewportSize({width,height:812});
  await page.addInitScript(role=>sessionStorage.setItem('e2e-identity',JSON.stringify({org:'org_e2e_fab_a',role})),role);
  await page.route(/^https:\/\//,r=>r.abort());await page.goto('/');
  const heading=page.locator('.product-heading-actions'), fab=page.getByRole('button',{name:'Acciones r\u00e1pidas'});
  await expect(heading).toBeVisible();await expect(fab).toBeHidden();
  if(width>760){if(role==='admin')await expect(heading.getByRole('button',{name:'Importar',exact:true})).toBeVisible();return;}
  await expect(heading.locator('.heading-action-desktop').first()).toBeHidden();
  expect((await heading.getByRole('button',{name:'Escanear',exact:true}).boundingBox()).height).toBeGreaterThan(44);
  await page.evaluate(()=>scrollTo(0,document.documentElement.scrollHeight));await expect(fab).toBeVisible();
  for(const appearance of appearances) {
   await setAppearance(page, appearance);
   expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
   const box=await fab.boundingBox(), sidebar=await page.locator('.sidebar').boundingBox();
   expect(box.y+box.height).toBeLessThanOrEqual(sidebar.y);
  }
  await page.evaluate(()=>scrollTo(0,0));await expect(fab).toBeHidden();
  await page.evaluate(()=>scrollTo(0,document.documentElement.scrollHeight));await expect(fab).toBeVisible();
  await fab.click();
  if(role==='admin'){
   await expect(page.locator('#product-quick-menu')).toBeVisible();await page.keyboard.press('Escape');await expect(fab).toBeFocused();
   await fab.click();await page.mouse.click(1,100);await expect(page.locator('#product-quick-menu')).toBeHidden();
   await fab.click();await page.locator('#product-quick-menu').getByRole('button',{name:'Nuevo producto',exact:true}).click();
  }
  await expect(page.getByRole('dialog')).toBeVisible();await expect(fab).toBeHidden();
 });
}
