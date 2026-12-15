def get_flat_menu(menu, prefix="", in_apps=False):
    """
    Recursively flattens the menu for Global Search.
    Supports both old (string) and new (object) configurations.
    """
    flat = {}
    
    for key, val in menu.items():
        # 1. Resolve the Display Label (Check for 'label' key, fallback to JSON key)
        label = val.get("label", key) if isinstance(val, dict) else key
        
        # 2. Identify if this is a Category (Folder)
        # It's a folder if it has an 'items' key OR if it's a dict WITHOUT a 'cmd' key
        is_folder = isinstance(val, dict) and ("items" in val or "cmd" not in val)
        
        if is_folder:
            sub_menu = val.get("items", val)
            new_prefix = f"{prefix} > {label}" if prefix else label
            flat.update(get_flat_menu(sub_menu, new_prefix))
        else:
            display_name = f"{label}    ({prefix})" if prefix else label
            rofi_entry = f"{display_name}"
            
            flat[rofi_entry] = val
            
    return flat