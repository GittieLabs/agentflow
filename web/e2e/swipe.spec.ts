import { test } from "@playwright/test";
// Temporary: what this browser makes of a tap after a swipe, on a page with none of our code
test.use({ hasTouch: true });
for (const action of ["none", "auto"]) for (const rest of [0, 100]) for (const wait of [0, 400, 1500]) {
  test(`blank ${action} rest ${rest} wait ${wait}`, async ({ page }) => {
    await page.setContent(`<body style="margin:0"><div id="a" style="touch-action:${action};width:1200px;height:600px;background:#ddd"></div>`);
    await page.evaluate(() => { let n = 0; document.addEventListener("click", () => { document.title = String(++n); }); });
    const fingers = await page.context().newCDPSession(page);
    const touch = (type: string, ...at: { x: number; y: number }[]) => fingers.send("Input.dispatchTouchEvent", { type: type as "touchStart", touchPoints: at });
    let heard = 0;
    for (let turn = 0; turn < 5; turn++) {
      const before = Number(await page.title());
      await touch("touchStart", { x: 816, y: 300 });
      for (let part = 1; part <= 6; part++) await touch("touchMove", { x: 816 - (406 * part) / 6, y: 300 });
      await page.waitForTimeout(rest);
      await touch("touchEnd");
      await page.waitForTimeout(wait);
      await page.touchscreen.tap(510, 300);
      await page.waitForTimeout(500);
      if (Number(await page.title()) > before) heard++;
    }
    console.log(`SWIPE touch-action ${action}, rest ${rest}, wait ${wait}: ${heard} of 5 taps clicked`);
  });
}
