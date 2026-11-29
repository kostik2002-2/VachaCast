//! Daily, salted listener estimates. Raw addresses and user agents are never stored.
use super::*;

pub(super) fn migrate(c: &mut Connection) -> Result<()> {
    let tx = c.transaction()?;
    tx.execute_batch("CREATE TABLE IF NOT EXISTS listener_stats_meta(singleton INTEGER PRIMARY KEY CHECK(singleton=1),salt BLOB NOT NULL CHECK(length(salt)=32),started REAL NOT NULL);
    CREATE TABLE IF NOT EXISTS listener_days(day INTEGER NOT NULL,fingerprint BLOB NOT NULL CHECK(length(fingerprint)=32),PRIMARY KEY(day,fingerprint));
    PRAGMA user_version=9;")?;
    tx.execute(
        "INSERT OR IGNORE INTO listener_stats_meta VALUES(1,?1,?2)",
        params![rand::random::<[u8; 32]>().as_slice(), crate::now()],
    )?;
    tx.commit()?;
    Ok(())
}
impl Db {
    pub fn listener_salt(&self) -> Result<[u8; 32]> {
        let value: Vec<u8> = self.connection.lock().unwrap().query_row(
            "SELECT salt FROM listener_stats_meta WHERE singleton=1",
            [],
            |r| r.get(0),
        )?;
        value
            .try_into()
            .map_err(|_| anyhow::anyhow!("Invalid listener salt"))
    }
    pub fn record_listeners(&self, rows: &[(i64, [u8; 32])], at: f64) -> Result<()> {
        let mut c = self.connection.lock().unwrap();
        let tx = c.transaction()?;
        {
            let mut insert =
                tx.prepare_cached("INSERT OR IGNORE INTO listener_days VALUES(?1,?2)")?;
            for (day, id) in rows {
                insert.execute(params![day, id.as_slice()])?;
            }
        }
        // More than a complete calendar year, including leap years.
        tx.execute(
            "DELETE FROM listener_days WHERE day<?1",
            [crate::statistics::day(at) - 400],
        )?;
        tx.commit()?;
        Ok(())
    }
    pub fn listener_totals(&self, at: f64) -> Result<serde_json::Value> {
        let c = self.connection.lock().unwrap();
        let today = crate::statistics::day(at);
        // Unix day 0 is Thursday; local weeks begin on Monday.
        let week = today - (today + 3).rem_euclid(7);
        let boundary = |modifier: &str| -> Result<i64> {
            Ok(c.query_row(
                "SELECT CAST(strftime('%s',date(?1,'unixepoch','+3 hours',?2)) AS INTEGER)/86400",
                params![at, modifier],
                |r| r.get(0),
            )?)
        };
        let month = boundary("start of month")?;
        let year = boundary("start of year")?;
        let count = |from: i64| -> Result<i64> {
            Ok(c.query_row(
                "SELECT count(DISTINCT fingerprint) FROM listener_days WHERE day>=?1 AND day<=?2",
                params![from, today],
                |r| r.get(0),
            )?)
        };
        let started: f64 = c.query_row(
            "SELECT started FROM listener_stats_meta WHERE singleton=1",
            [],
            |r| r.get(0),
        )?;
        Ok(
            serde_json::json!({"today":count(today)?,"week":count(week)?,"month":count(month)?,"year":count(year)?,"started_at":started,"timezone":"Europe/Moscow","periods":"calendar","as_of":at,"measurement":"salted_ip_user_agent_estimate","retention_days":400}),
        )
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn calendar_dedup_backup_and_restart() {
        let root =
            std::env::temp_dir().join(format!("vachacast-listeners-{}", rand::random::<u64>()));
        let db = Db::open(&root).unwrap();
        // 2026-01-01 00:00 Moscow, still 2025-12-31 UTC.
        let at = 1767214800.;
        let today = crate::statistics::day(at);
        db.record_listeners(
            &[
                (today, [1; 32]),
                (today, [1; 32]),
                (today - 1, [1; 32]),
                (today - 1, [2; 32]),
                (today - 3, [3; 32]),
                (today - 401, [4; 32]),
            ],
            at,
        )
        .unwrap();
        let totals = db.listener_totals(at).unwrap();
        assert_eq!(totals["today"], 1);
        assert_eq!(totals["week"], 3);
        assert_eq!(totals["month"], 1);
        assert_eq!(totals["year"], 1);
        assert_eq!(
            db.connection
                .lock()
                .unwrap()
                .query_row("SELECT count(*) FROM listener_days", [], |r| r
                    .get::<_, i64>(0))
                .unwrap(),
            4
        );
        let salt = db.listener_salt().unwrap();
        db.backup(&root.join("backup.sqlite3")).unwrap();
        drop(db);
        let db = Db::open(&root).unwrap();
        assert_eq!(salt, db.listener_salt().unwrap());
        assert_eq!(db.listener_totals(at).unwrap(), totals);
        drop(db);
        let copy = Connection::open(root.join("backup.sqlite3")).unwrap();
        assert_eq!(
            copy.query_row("SELECT count(*) FROM listener_days", [], |r| r
                .get::<_, i64>(0))
                .unwrap(),
            4
        );
        drop(copy);
        std::fs::remove_dir_all(root).unwrap();
    }
}
