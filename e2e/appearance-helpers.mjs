export const appearances = ["actual", "pastel"].flatMap(identity => [
  { identity, theme: "light", system: "light" }, { identity, theme: "dark", system: "dark" },
  { identity, theme: "system", system: "light" }, { identity, theme: "system", system: "dark" },
]);
export async function setAppearance(page, appearance) {
  await page.emulateMedia({ colorScheme: appearance.system });
  await page.evaluate(({ identity, theme }) => {
    if (identity === "actual") delete document.documentElement.dataset.identity;
    else document.documentElement.dataset.identity = identity;
    if (theme === "system") delete document.documentElement.dataset.theme;
    else document.documentElement.dataset.theme = theme;
  }, appearance);
  await page.evaluate(() => document.fonts.ready);
}
