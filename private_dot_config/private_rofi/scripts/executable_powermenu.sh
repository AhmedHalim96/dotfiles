#!/usr/bin/env bash

# Define options with Nerd Font icons
lock=""
logout=""
sleep=""
reboot=""
shutdown=""

# Create the list for Rofi
options="$lock\n$logout\n$sleep\n$reboot\n$shutdown"

# Launch Rofi
chosen="$(echo -e "$options" | rofi -no-config -dmenu -theme ~/.config/rofi/powermenu.rasi -p "Power Menu")"

# Execute based on choice
case $chosen in
$lock)
  hyprlock
  ;; # Or swaylock / hyprctl dispatch workspace empty
$logout)
  hyprctl dispatch exit
  ;;
$sleep)
  systemctl suspend
  ;;
$reboot)
  systemctl reboot
  ;;
$shutdown)
  systemctl poweroff
  ;;
esac
