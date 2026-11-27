import { appearances, setAppearance } from "./appearance-helpers.mjs";
import { test, expect } from '@playwright/test';
for (const width of [1280,900,600,375,320]) for (const appearance of appearances) {
 test(`menu Caja ${width} ${appearance.identity} ${appearance.theme} ${appearance.system}`, async ({page}) => {
  await page.setViewportSize({width,height:900});
  await page.route(/^https:\/\//,r=>r.abort());
  await page.goto('/');
  await setAppearance(page, appearance);
  await page.getByRole('navigation').getByRole('button',{name:'Caja',exact:true}).click();
  const toggle=page.locator('.cash-title-toggle'), menu=page.locator('#cash-tabs');
  for (const name of ['Cobrar','Historial','Cierre']) {
   await toggle.click(); await expect(menu).toBeVisible();
   await menu.getByRole('button',{name,exact:true}).click();
   await toggle.click(); await expect(menu).toBeVisible();
   await expect(menu.getByRole('button',{name,exact:true})).toHaveAttribute('aria-current','page');
   await page.waitForTimeout(200);
   const b=await menu.boundingBox();
   expect(b.x).toBeGreaterThanOrEqual(0); expect(b.x+b.width).toBeLessThanOrEqual(width);
   expect(await page.evaluate(()=>document.documentElement.scrollWidth<=innerWidth)).toBe(true);
   expect(await menu.evaluate(el=>{const r=el.getBoundingClientRect();return el.contains(document.elementFromPoint(r.x+r.width/2,r.y+r.height/2));})).toBe(true);
   await page.keyboard.press('Escape'); await expect(menu).toBeHidden(); await expect(toggle).toBeFocused();
   await toggle.click(); await page.locator('.main-content').click({position:{x:width-250,y:350}}); await expect(menu).toBeHidden();
  }
  await page.emulateMedia({reducedMotion:'reduce'});
  await toggle.click(); await expect(menu).toBeVisible(); await toggle.click(); await expect(menu).toBeHidden();
 });
}
