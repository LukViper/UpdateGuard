/// Values firmware vendors leave in DMI/SMBIOS fields instead of real data.
const PLACEHOLDERS: &[&str] = &[
    "to be filled by o.e.m.",
    "to be filled by oem",
    "default string",
    "system product name",
    "system manufacturer",
    "system version",
    "not applicable",
    "not specified",
    "none",
    "n/a",
    "invalid",
    "oem",
    "o.e.m.",
    "0",
    "",
];

/// Trims a raw value and drops vendor placeholders.
pub fn clean(value: &str) -> Option<String> {
    let trimmed = value.trim().trim_matches(char::from(0)).trim();
    if PLACEHOLDERS.contains(&trimmed.to_ascii_lowercase().as_str()) {
        None
    } else {
        Some(trimmed.to_string())
    }
}

pub fn clean_opt(value: Option<&str>) -> Option<String> {
    value.and_then(clean)
}

/// Normalises "0x10DE", "10de", "VEN_10DE" to "10de".
pub fn hex_id(value: &str) -> Option<String> {
    let v = value.trim().trim_start_matches("0x").trim_start_matches("0X").to_ascii_lowercase();
    if v.len() == 4 && v.chars().all(|c| c.is_ascii_hexdigit()) {
        Some(v)
    } else {
        None
    }
}

/// NVIDIA Windows driver versions encode the public version in the last five digits:
/// `32.0.15.6636` -> `566.36`, `31.0.15.5222` -> `552.22`.
pub fn nvidia_windows_to_public(version: &str) -> Option<String> {
    let parts: Vec<&str> = version.trim().split('.').collect();
    if parts.len() != 4 || !parts.iter().all(|p| !p.is_empty() && p.chars().all(|c| c.is_ascii_digit())) {
        return None;
    }
    let tail = format!("{}{}", parts[2], parts[3]);
    if tail.len() < 5 {
        return None;
    }
    let last5 = &tail[tail.len() - 5..];
    Some(format!("{}.{}", &last5[..3], &last5[3..]))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn placeholders_are_dropped() {
        assert_eq!(clean("  To Be Filled By O.E.M. "), None);
        assert_eq!(clean("Default string"), None);
        assert_eq!(clean("ASUSTeK COMPUTER INC.\n"), Some("ASUSTeK COMPUTER INC.".into()));
    }

    #[test]
    fn hex_ids_normalise() {
        assert_eq!(hex_id("0x10DE"), Some("10de".into()));
        assert_eq!(hex_id("25ad"), Some("25ad".into()));
        assert_eq!(hex_id("0x10de1"), None);
        assert_eq!(hex_id("zzzz"), None);
    }

    #[test]
    fn nvidia_version_conversion() {
        assert_eq!(nvidia_windows_to_public("32.0.15.6636"), Some("566.36".into()));
        assert_eq!(nvidia_windows_to_public("31.0.15.5222"), Some("552.22".into()));
        assert_eq!(nvidia_windows_to_public("30.0.14.7141"), Some("471.41".into()));
        assert_eq!(nvidia_windows_to_public("566.36"), None);
        assert_eq!(nvidia_windows_to_public("a.b.c.d"), None);
    }
}
