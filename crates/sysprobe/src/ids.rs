//! Minimal parser for the `pci.ids` / `usb.ids` databases (hwdata format).

use std::collections::HashMap;

#[derive(Debug, Default)]
pub struct IdDatabase {
    vendors: HashMap<String, (String, HashMap<String, String>)>,
}

impl IdDatabase {
    pub fn parse(content: &str) -> Self {
        let mut vendors: HashMap<String, (String, HashMap<String, String>)> = HashMap::new();
        let mut current: Option<String> = None;
        for line in content.lines() {
            if line.starts_with('#') || line.trim().is_empty() {
                continue;
            }
            // Class section ("C 03  Display controller") ends the vendor list.
            if line.starts_with("C ") {
                break;
            }
            if let Some(rest) = line.strip_prefix('\t') {
                if rest.starts_with('\t') {
                    continue; // subsystem line
                }
                if let (Some(vendor), Some((id, name))) = (&current, split_id(rest)) {
                    if let Some(entry) = vendors.get_mut(vendor) {
                        entry.1.insert(id, name);
                    }
                }
            } else if let Some((id, name)) = split_id(line) {
                vendors.insert(id.clone(), (name, HashMap::new()));
                current = Some(id);
            } else {
                current = None;
            }
        }
        Self { vendors }
    }

    pub fn vendor(&self, vendor_id: &str) -> Option<&str> {
        self.vendors.get(vendor_id).map(|(n, _)| n.as_str())
    }

    pub fn device(&self, vendor_id: &str, device_id: &str) -> Option<&str> {
        self.vendors.get(vendor_id).and_then(|(_, d)| d.get(device_id)).map(String::as_str)
    }
}

fn split_id(line: &str) -> Option<(String, String)> {
    let (id, name) = line.split_once("  ")?;
    let id = id.trim().to_ascii_lowercase();
    if id.len() == 4 && id.chars().all(|c| c.is_ascii_hexdigit()) {
        Some((id, name.trim().to_string()))
    } else {
        None
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn parses_vendor_and_device() {
        let db = IdDatabase::parse(
            "# comment\n10de  NVIDIA Corporation\n\t25ad  GA107 [GeForce RTX 2050]\n\t\t1043 16f2  Sub\n14c3  MEDIATEK Corp.\n\t7961  MT7921 802.11ax PCI Express Wireless Network Adapter\nC 03  Display controller\n\t00  VGA\n",
        );
        assert_eq!(db.vendor("10de"), Some("NVIDIA Corporation"));
        assert_eq!(db.device("10de", "25ad"), Some("GA107 [GeForce RTX 2050]"));
        assert_eq!(db.device("14c3", "7961").map(|s| s.starts_with("MT7921")), Some(true));
        assert_eq!(db.device("10de", "ffff"), None);
    }
}
