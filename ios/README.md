# Memento Mori on iPhone and iPad

The iPhone and iPad app is the web app, added to the home screen from Safari. It needs no Apple account and no App
Store. `ios/` holds only a small **test shell** (one full-screen WKWebView, `MementoMori/main.swift`) that CI runs on
the iOS Simulator to take screenshots. Publishing to the App Store or TestFlight comes later and is not prepared here.

## Test it on your own iPhone or iPad today

1. Open **Safari** (it must be Safari) and go to <https://mementomori.carbonlg.com/aprende/>.
2. Sign in with your email. On the "Check your email" screen, type the **6-digit code** from the email.
3. Tap the **Share** button (the square with an arrow pointing up), then **Add to Home Screen**, then **Add**.
4. Open **Memento Mori** from the home screen. It opens full screen, without Safari's bar.
5. Sign in again inside the app: the home-screen app keeps its own sign-in, separate from Safari. Type the code there;
   the link in the email opens Safari, not the app.
6. For daily reminders: Perfil → "Recordatorio diario" inside the home-screen app, then allow notifications. iOS sends
   web reminders only to an app on the home screen, on iOS 16.4 or newer.

What to check: the top bar clears the notch, the bottom tabs clear the home bar, the character moves (or shows its
picture), the voice speaks Spanish after your first tap, and Pago opens Stripe and comes back to the app.

## Screenshots from CI (no Mac needed)

The **iOS** workflow (`.github/workflows/ios.yml`) runs on a GitHub macOS runner: it builds the shell for the Simulator
(unsigned, `build-sim.sh`), starts the test backend, and opens the main screens on an iPhone and an iPad simulator, in
the shell and in Safari (`sim-screens.sh`). It runs when `ios/` changes, or by hand: GitHub → Actions → iOS → Run
workflow. The pictures are in the run's **ios-screens** artifact (Summary page, bottom).

The everyday checks run in the main CI too: Playwright's WebKit (Safari's engine) with iPhone and iPad screens
(`aprende/playwright.config.ts`, projects `iphone` and `ipad`; `aprende/e2e/ios.spec.ts`).

Run the shell on a Mac yourself: `bash ios/build-sim.sh`, then
`xcrun simctl install booted ios/build/MementoMori.app && xcrun simctl launch booted tech.bailment.carbon.mementomori -url https://mementomori.carbonlg.com/aprende/`.
