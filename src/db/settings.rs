//! Station identity and owner credentials; kept in the online SQLite backup.
use super::*;
use serde::Deserialize;

#[derive(Clone, Debug, Serialize, Deserialize)]
#[serde(deny_unknown_fields)]
pub struct RadioSettings {
    pub name: String,
    pub description: String,
    pub revision: i64,
}
impl RadioSettings {
    pub fn validate(&mut self) -> Result<()> {
        self.name = self.name.trim().into();
        self.description = self.description.trim().into();
        ensure!(
            !self.name.is_empty() && self.name.chars().count() <= 120 && self.name.len() <= 480,
            "Invalid station name"
        );
        ensure!(
            self.description.chars().count() <= 500 && self.description.len() <= 2000,
            "Invalid station description"
        );
        ensure!(
            !self
                .name
                .chars()
                .chain(self.description.chars())
                .any(char::is_control),
            "Invalid station characters"
        );
        ensure!(self.revision >= 0, "Invalid station revision");
        Ok(())
    }
}
pub(super) fn migrate(c: &mut Connection) -> Result<()> {
    let tx = c.transaction()?;
    tx.execute_batch("CREATE TABLE IF NOT EXISTS radio_settings(singleton INTEGER PRIMARY KEY CHECK(singleton=1),name TEXT NOT NULL,description TEXT NOT NULL,revision INTEGER NOT NULL DEFAULT 0);
    INSERT OR IGNORE INTO radio_settings VALUES(1,'Моя радиостанция','',0);
    CREATE TABLE IF NOT EXISTS admin_credentials(singleton INTEGER PRIMARY KEY CHECK(singleton=1),salt BLOB NOT NULL CHECK(length(salt)=32),hash BLOB NOT NULL CHECK(length(hash)=32),algorithm TEXT NOT NULL,revision INTEGER NOT NULL);
    PRAGMA user_version=6;")?;
    tx.commit()?;
    Ok(())
}
pub struct SavedPassword {
    pub salt: [u8; 32],
    pub hash: [u8; 32],
    pub revision: i64,
}
impl Db {
    pub fn radio_settings(&self) -> Result<RadioSettings> {
        Ok(self.connection.lock().unwrap().query_row(
            "SELECT name,description,revision FROM radio_settings WHERE singleton=1",
            [],
            |r| {
                Ok(RadioSettings {
                    name: r.get(0)?,
                    description: r.get(1)?,
                    revision: r.get(2)?,
                })
            },
        )?)
    }
    pub fn save_radio_settings(&self, mut value: RadioSettings) -> Result<RadioSettings> {
        value.validate()?;
        let c = self.connection.lock().unwrap();
        ensure!(c.execute("UPDATE radio_settings SET name=?1,description=?2,revision=revision+1 WHERE singleton=1 AND revision=?3", params![value.name,value.description,value.revision])? == 1, "Station settings conflict");
        value.revision += 1;
        Ok(value)
    }
    pub fn admin_password(&self) -> Result<Option<SavedPassword>> {
        let c = self.connection.lock().unwrap();
        let row = c
            .query_row(
                "SELECT salt,hash,algorithm,revision FROM admin_credentials WHERE singleton=1",
                [],
                |r| {
                    Ok((
                        r.get::<_, Vec<u8>>(0)?,
                        r.get::<_, Vec<u8>>(1)?,
                        r.get::<_, String>(2)?,
                        r.get::<_, i64>(3)?,
                    ))
                },
            )
            .optional()?;
        let Some((salt, hash, algorithm, revision)) = row else {
            return Ok(None);
        };
        ensure!(
            algorithm == "pbkdf2-sha256-600000" && revision > 0,
            "Unsupported stored credentials"
        );
        Ok(Some(SavedPassword {
            salt: salt
                .try_into()
                .map_err(|_| anyhow::anyhow!("Invalid stored salt"))?,
            hash: hash
                .try_into()
                .map_err(|_| anyhow::anyhow!("Invalid stored hash"))?,
            revision,
        }))
    }
    pub fn save_admin_password(
        &self,
        salt: &[u8; 32],
        hash: &[u8; 32],
        revision: i64,
    ) -> Result<()> {
        let c = self.connection.lock().unwrap();
        let changed = if revision == 0 {
            c.execute(
                "INSERT OR IGNORE INTO admin_credentials VALUES(1,?1,?2,'pbkdf2-sha256-600000',1)",
                params![salt.as_slice(), hash.as_slice()],
            )?
        } else {
            c.execute("UPDATE admin_credentials SET salt=?1,hash=?2,revision=revision+1 WHERE singleton=1 AND revision=?3", params![salt.as_slice(),hash.as_slice(),revision])?
        };
        ensure!(changed == 1, "Credentials conflict");
        Ok(())
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn settings_cas_backup_and_restart() {
        let root =
            std::env::temp_dir().join(format!("vachacast-settings-{}", rand::random::<u64>()));
        let db = Db::open(&root).unwrap();
        let mut v = db.radio_settings().unwrap();
        let stale = v.clone();
        v.name = "  Test Radio  ".into();
        v.description = "Music & words".into();
        let v = db.save_radio_settings(v).unwrap();
        assert_eq!(v.name, "Test Radio");
        assert_eq!(v.revision, 1);
        assert!(db.save_radio_settings(stale).is_err());
        let mut invalid = v.clone();
        invalid.name = "bad\r\nheader".into();
        assert!(db.save_radio_settings(invalid).is_err());
        db.save_admin_password(&[1; 32], &[2; 32], 0).unwrap();
        assert!(db.save_admin_password(&[3; 32], &[4; 32], 0).is_err());
        db.backup(&root.join("backup.sqlite3")).unwrap();
        drop(db);
        let db = Db::open(&root).unwrap();
        assert_eq!(db.radio_settings().unwrap().name, "Test Radio");
        assert_eq!(db.admin_password().unwrap().unwrap().hash, [2; 32]);
        drop(db);
        let copy = Connection::open(root.join("backup.sqlite3")).unwrap();
        assert_eq!(
            copy.query_row("SELECT name FROM radio_settings", [], |r| r
                .get::<_, String>(0))
                .unwrap(),
            "Test Radio"
        );
        drop(copy);
        std::fs::remove_dir_all(root).unwrap();
    }
}
