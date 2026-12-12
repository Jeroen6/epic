# DSCOVR:EPIC Image Viewer

![The viewer in a wooden case: Earth, Sun and the quick menu](./doc/img/hero.jpg)

A picture frame for a [Raspberry Pi Zero W](https://www.raspberrypi.com/products/raspberry-pi-zero-w/) with a [Pimoroni HyperPixel 2.1 Round](https://shop.pimoroni.com/products/hyperpixel-round) touch screen. It shows either:

- **Earth**: the newest pictures from the [Earth Polychromatic Imaging Camera](https://epic.gsfc.nasa.gov/) on NASA's [DSCOVR](https://www.nesdis.noaa.gov/current-satellite-missions/currently-flying/dscovr-deep-space-climate-observatory) satellite, 1.5 million km away at L1, cropped so the earth fills the round screen. DSCOVR moves in a [Lissajous orbit](https://en.wikipedia.org/wiki/Lissajous_orbit), so the earth's size in each picture is worked out from the satellite's position in the metadata.
- **Sun**: near real-time pictures from NASA's [Solar Dynamics Observatory](https://sdo.gsfc.nasa.gov/data/) in any AIA or HMI channel, every 10 minutes, with SDO's caption hidden.

Version 3 runs on Raspberry Pi OS Lite (Bookworm) without a desktop, the same way as its sibling project PiZeroAirRadar: it draws straight to the screen, has a settings page in the browser, sets up Wi-Fi from your phone and updates itself from GitHub.

## Using it

- **Tap** the screen: earth shows the next picture; sun plays all kept pictures as a short film.
- **Hold a finger on the screen for 1.5 s**: quick menu, a honeycomb of seven hexagons: the picture's time in the middle, around it one Earth/Sun toggle (switches and closes the menu), next, play, close, Wi-Fi (a QR code of the settings page, its address, and Reset Wi-Fi) and brightness (25, 50, 75, 100 % per tap). Tap outside the hexagons to close. While it is open the bottom edge shows the version and IP address.
- **Settings page**: **http://epic.local/** (or the Pi's IP address). Each viewer also answers to its own name, **epic-XXXX.local** (the last four characters of its MAC address, as in its setup network EPIC-setup-XXXX), so two viewers on one network never get mixed up; the round screen and its QR code show that name, made for a phone on the same network. The bar at the top switches between Earth and Sun. Below it you swipe through all kept pictures, with when each was taken and, for Earth, the point in the middle of the view and DSCOVR's distance; "Show this" puts one on the round screen. Further down: status, and every setting below. Changes apply at once, no restart.
- While there are no pictures yet the round screen shows what the downloads are doing. Without internet the kept pictures keep showing; with none at all it says so and retries every 5 minutes.

## Settings page

![The settings page on a phone: Earth and Sun](./doc/img/settings.jpg)



| Setting | Default | Meaning |
| --- | --- | --- |
| `source` | `earth` | `earth` or `sun` |
| `earth_collection` | `natural` | `natural` or `enhanced` (colour-enhanced) |
| `earth_keep`, `earth_check_minutes` | 14, 120 | Pictures kept, and how often to ask NASA for new ones |
| `earth_crop` | on | Crop to the earth's edge |
| `earth_slide_seconds`, `earth_fade_seconds` | 20, 1 | Time per picture, and the fade between pictures |
| `sun_channel` | `0193` | AIA `0094` `0131` `0171` `0193` `0211` `0304` `0335` `1600` `1700`, HMI `HMIIC` `HMII` `HMIIF` `HMIB` `HMIBC` `HMID` |
| `sun_resolution` | 512 | Download size, 512 or 1024 px |
| `sun_keep`, `sun_check_minutes` | 144, 10 | About a day of pictures |
| `sun_remove_text` | on | Hide SDO's caption |
| `sun_slide_seconds`, `sun_fade_seconds` | 0.6, 0.5 | A slow, continuous film |
| `play_frame_seconds` | 0.15 | Time per picture when playing (tap) |
| `fps` | 15 | Frame rate during fades; between fades nothing is drawn |
| `show_date` | off | Date and time of the picture along the bottom edge |
| `brightness` | 50 | Backlight, percent |
| `dimming` | false | Only used without the PWM backlight below (the standard Pimoroni setup): then dims by writing the PWM registers directly, which can turn the screen dark |
| `night_off`, `night_from`, `night_to` | off, 23:00, 07:00 | Screen off at night; a tap lights it for a minute |
| `rotation` | 0 | Turn the picture 90, 180 or 270 degrees clockwise |
| `touch_swap_xy`, `touch_invert_x`, `touch_invert_y` | off | Only if taps land in the wrong place |
| `wifi_setup` | on | Open the EPIC-setup-XXXX network when offline |
| `update_channel`, `auto_update`, `auto_update_every` | `stable`, off, `weekly` | Updates from GitHub |
| `web_port` | 80 | Settings page port; 0 turns it off |
| `language` | `en` | `en` or `nl` |

The file is `/etc/epic/config.json`. After editing it by hand: `sudo systemctl restart epic`.

## Install

1. With [Raspberry Pi Imager](https://www.raspberrypi.com/software/) write **Raspberry Pi OS Lite (32-bit), Bookworm** (under "Raspberry Pi OS (other)", Legacy if a newer release is the default). In the customisation set hostname `epic`, a username and password, your Wi-Fi and SSH.
2. Boot the Pi with the HyperPixel attached (the screen stays black for now) and log in over SSH: `ssh <user>@epic.local`
3. Install:

   ```bash
   sudo apt-get install -y git
   git clone https://github.com/Jeroen6/epic.git
   cd epic
   sudo bash install.sh
   ```

4. **Power-cycle** the Pi (unplug for 10 s; a warm reboot can leave the panel black). It starts showing pictures by itself.

`install.sh` builds Pimoroni's HyperPixel 2.1 Round overlay at a pinned commit, sets up the legacy DPI display (with touch) in `config.txt` (a backup is made), installs `python3-pygame` and the viewer in `/opt/epic`, `epic.service` (starts at boot, restarts on failure) and `/etc/epic/config.json`, and turns off the console login on the round screen. No pip packages are needed. Undo with `sudo bash uninstall.sh`.

Display trouble? `epic-check`, and `journalctl -u epic -f` for the log.

### Wi-Fi setup

If the viewer has no network 90 seconds after it starts, it opens its own Wi-Fi network **EPIC-setup-XXXX** (the last four characters of its MAC address). The round screen shows a QR code, the password and the steps: join it with your phone, the setup page opens by itself (or go to http://10.42.0.1), pick your Wi-Fi and type its password. If joining fails, the setup network comes back with the reason on screen. To change networks on purpose: quick menu, Wi-Fi setup, or the Wi-Fi box on the settings page. This replaces comitup and needs nothing extra: it uses Bookworm's NetworkManager.

### Updates

```bash
sudo epic-update             # install the newest release, if there is one
sudo epic-update --check     # only check
sudo epic-update --rollback  # back to the version before the last update
sudo epic-update --alpha     # this once, the newest commit on main
```

Or on the settings page under Software, with an optional automatic update at 03:00. An update is tested without a screen first and rolled back if the viewer does not keep running. **Releases** are tags like `v3.0.0` (the older `V2` and `AIA_V1` tags are ignored):

```bash
git tag v3.0.0
git push origin main v3.0.0
```

## Run it on a PC

```powershell
py -m pip install pygame
py -m epic                 # 480x480 window, settings page on http://localhost:8080/
py -m epic --source sun
py -m epic --offline       # only the kept pictures
```

Click = tap, right-click or `M` = quick menu, `N` = next, `P` = play, `Esc` = quit. Pictures are kept in `%USERPROFILE%\.epic`.

## How it stays light on a Pi Zero W

- Each picture is cropped and scaled to 480x480 once, when it is downloaded (with a 160 px thumbnail for the gallery and its details in a small JSON file next to it), in a background thread at low priority. The slideshow only loads ready-made 50 KB JPEGs, and loads the next one ahead while nothing moves.
- Between fades nothing is drawn and the screen is not touched: the CPU is idle. The main loop wakes 20 times a second to read the touch screen.
- No X desktop: it writes to the framebuffer directly, which frees most of the Zero's 512 MB.
- Downloads have timeouts and retries; a stalled connection never freezes the screen. IPv4 is tried first, because sdo.gsfc.nasa.gov publishes an IPv6 address that does not answer.
- Dimming uses the BCM2835's hardware PWM on GPIO 19 through `/sys/class/pwm`; see the next section.
- Wooden turned enclosure was made by a local artisan.

## Backlight: how EPIC differs from Pimoroni's setup

Pimoroni's overlay gives the backlight pin (GPIO 19) to the kernel's `gpio-backlight` driver: on or off only, and it overrides anything else that drives the pin. For dimming, `install.sh` changes that:

- It builds its own copy of Pimoroni's overlay (`/opt/epic/vendor/hyperpixel2r-epic.dts`, compiled to `overlays/hyperpixel2r.dtbo`) without the `gpio-backlight` node. The display pin setup that node carried moves to the touch I2C node. Pimoroni's file itself is not changed.
- In `config.txt`, inside the block marked "EPIC viewer display": `dtoverlay=pwm,pin=19,func=2` (the stock Raspberry Pi overlay; GPIO 19 becomes PWM1, which the Zero W's missing analogue audio leaves free) and `gpio=19=op,dh` (the firmware switches the backlight on at power-up).
- The viewer dims through `/sys/class/pwm/pwmchip0/pwm1`. If that is missing, it switches GPIO 19 fully on.

At boot the screen is dark for a few seconds, then full, then dimmed once the viewer starts.

**Back to the standard Pimoroni way** (backlight always on, no dimming):

```
sudo dtc -q -@ -I dts -O dtb -o /boot/firmware/overlays/hyperpixel2r.dtbo /opt/epic/vendor/hyperpixel2r/src/hyperpixel2r-overlay.dts
sudo sed -i -E '/^(dtoverlay=pwm,pin=19,func=2|gpio=19=op,dh)$/d' /boot/firmware/config.txt
sudo reboot
```

Running `install.sh` again puts the EPIC way back. `uninstall.sh` removes both.

## Layout

```
epic/              the app (python -m epic)
  __main__.py      main loop: slideshow, touch, quick menu, night mode
  sources.py       earth (EPIC API) and sun (SDO) downloads, kept pictures, background fetcher
  render.py        drawing: fade, bottom-edge text, quick menu, Wi-Fi screen
  display.py       output: /dev/fb0, a desktop window, or nothing
  touch.py         taps and long presses from the ft5x06 touch controller
  backlight.py     brightness through hardware PWM
  wifi.py          Wi-Fi setup network through NetworkManager (nmcli)
  update.py        updates for the settings page (the work is in tools/epic-update.py)
  config.py        defaults, checks, loading and saving config.json
  i18n.py, lang/   English and Dutch texts
  web/             settings page and Wi-Fi setup page (standard library http.server)
  data/fonts/      Inter Tight (SIL OFL)
system/            systemd units
tools/             epic-update.py, epic-check
```

## Licences and credits

The code is under the [MIT License](LICENSE). It is a rewrite of the original EPIC viewer by Matt Gray ([github.com/NatGrayYes/epic](https://github.com/NatGrayYes/epic)), on which this repository was started.

- Earth pictures: NASA EPIC team, DSCOVR. Sun pictures: courtesy of NASA/SDO and the AIA, EVE, and HMI science teams. NASA pictures are not copyrighted; they are downloaded at run time, not included here, and their use does not imply endorsement by NASA.
- Inter Tight font by The Inter Project Authors, under the SIL Open Font License 1.1 (`epic/data/fonts/OFL.txt`).
- Pimoroni hyperpixel2r: the display overlay and panel init, fetched from Pimoroni's repository at install time, not included here.
- Installed from Raspberry Pi OS, not included here: pygame (LGPL-2.1), python3-qrcode (BSD), Avahi (LGPL-2.1), NetworkManager.
