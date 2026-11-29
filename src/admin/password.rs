//! PBKDF2 runs on blocking workers; credential lock serializes login/rotation.
use super::*;
pub(super) const ROUNDS: u32 = 600_000;

const FAILURE_WINDOW: Duration = Duration::from_secs(30 * 60);
#[derive(Default)]
pub(super) struct LoginThrottle {
    failures: u8,
    penalty: u32,
    last_failure: Option<Instant>,
    blocked_until: Option<Instant>,
}
impl LoginThrottle {
    fn retry_after(&mut self, now: Instant) -> Option<u64> {
        if self
            .last_failure
            .is_some_and(|at| now.duration_since(at) >= FAILURE_WINDOW)
        {
            self.clear();
        }
        let until = self.blocked_until?;
        if until <= now {
            self.blocked_until = None;
            return None;
        }
        let left = until.duration_since(now);
        Some(left.as_secs() + u64::from(left.subsec_nanos() > 0))
    }
    fn failed(&mut self, now: Instant) {
        self.last_failure = Some(now);
        self.failures += 1;
        if self.failures >= 5 {
            let seconds = (60u64 << self.penalty.min(4)).min(900);
            self.blocked_until = Some(now + Duration::from_secs(seconds));
            self.penalty = (self.penalty + 1).min(4);
            self.failures = 0;
        }
    }
    fn clear(&mut self) {
        *self = Self::default();
    }
}
fn throttled(seconds: u64) -> Response {
    let mut response = (
        StatusCode::TOO_MANY_REQUESTS,
        Json(json!({"error":"login_throttled","message":format!("Слишком много неверных попыток. Повторите вход через {seconds} с."),"retry_after_seconds":seconds})),
    ).into_response();
    response.headers_mut().insert(
        header::RETRY_AFTER,
        HeaderValue::from_str(&seconds.to_string()).expect("Bounded retry seconds"),
    );
    response
}

pub(super) struct Credential {
    pub salt: [u8; 32],
    pub hash: [u8; 32],
    pub revision: i64,
}
impl Credential {
    pub fn new(password: &str) -> Self {
        let salt = rand::random();
        Self {
            hash: derive(&salt, password),
            salt,
            revision: 0,
        }
    }
    fn matches(&self, password: &str) -> bool {
        equal_hash(&self.hash, &derive(&self.salt, password))
    }
}
fn derive(salt: &[u8; 32], password: &str) -> [u8; 32] {
    let mut hash = [0; 32];
    pbkdf2::pbkdf2_hmac::<Sha256>(password.as_bytes(), salt, ROUNDS, &mut hash);
    hash
}
pub(super) async fn login(
    State(app): State<App>,
    headers: HeaderMap,
    Json(input): Json<Login>,
) -> Response {
    if !app.admin.enabled {
        return disabled();
    }
    if !same_origin(&headers) {
        return error(
            StatusCode::FORBIDDEN,
            "origin",
            "Войдите со страницы этой станции",
        );
    }
    if input.password.len() > 256 {
        return error(
            StatusCode::BAD_REQUEST,
            "password",
            "Слишком длинный пароль",
        );
    }
    // Reject a blocked account before scheduling a password-hashing worker.
    if let Some(seconds) = app
        .admin
        .throttle
        .lock()
        .unwrap()
        .retry_after(Instant::now())
    {
        return throttled(seconds);
    }
    let Ok(permit) = app.admin.auth_slots.clone().try_acquire_owned() else {
        return error(
            StatusCode::TOO_MANY_REQUESTS,
            "busy",
            "Подождите перед следующей попыткой",
        );
    };
    tokio::task::spawn_blocking(move || {
        let _permit = permit;
        let admin = &app.admin;
        let credential = admin.credential.lock().unwrap();
        let mut throttle = admin.throttle.lock().unwrap();
        if let Some(seconds) = throttle.retry_after(Instant::now()) {
            return throttled(seconds);
        }
        // The credential lock serializes attempts; never hold the throttle lock
        // during PBKDF2: HTTP workers also consult it before spawning work.
        drop(throttle);
        let matches = credential.matches(&input.password);
        let mut throttle = admin.throttle.lock().unwrap();
        if !matches {
            throttle.failed(Instant::now());
            return error(
                StatusCode::UNAUTHORIZED,
                "wrong_password",
                "Неверный пароль",
            );
        }
        throttle.clear();
        drop(throttle);
        let session_token = token();
        let csrf = token();
        let mut sessions = admin.sessions.lock().unwrap();
        sessions.retain(|_, s| s.created.elapsed() < SESSION_LIFETIME);
        if sessions.len() >= 32
            && let Some(oldest) = sessions
                .iter()
                .min_by_key(|(_, s)| s.created)
                .map(|(k, _)| k.clone())
        {
            sessions.remove(&oldest);
        }
        sessions.insert(
            session_token.clone(),
            Session {
                created: Instant::now(),
                csrf: csrf.clone(),
            },
        );
        let mut response = Json(json!({"csrf":csrf})).into_response();
        response.headers_mut().insert(
            header::SET_COOKIE,
            admin.cookie(&session_token, SESSION_LIFETIME.as_secs()),
        );
        response
    })
    .await
    .unwrap_or_else(|_| {
        error(
            StatusCode::SERVICE_UNAVAILABLE,
            "auth",
            "Не удалось проверить пароль",
        )
    })
}
#[derive(Deserialize)]
#[serde(deny_unknown_fields)]
pub(super) struct ChangePassword {
    current_password: String,
    new_password: String,
    confirmation: String,
}
pub(super) async fn change(
    State(app): State<App>,
    headers: HeaderMap,
    Json(input): Json<ChangePassword>,
) -> Response {
    if let Some(r) = library::guard(&app, &headers, true) {
        return r;
    }
    if input.current_password.len() > 256
        || input.new_password.len() > 256
        || input.new_password.chars().count() < 24
        || input.new_password.chars().any(char::is_control)
        || input.new_password != input.confirmation
        || input.current_password == input.new_password
    {
        return error(
            StatusCode::BAD_REQUEST,
            "password",
            "Новый пароль должен отличаться от текущего, содержать от 24 символов, не более 256 байт и совпадать с повтором",
        );
    }
    // Reject a blocked account before scheduling a password-hashing worker.
    if let Some(seconds) = app
        .admin
        .throttle
        .lock()
        .unwrap()
        .retry_after(Instant::now())
    {
        return throttled(seconds);
    }
    let Ok(permit) = app.admin.auth_slots.clone().try_acquire_owned() else {
        return error(
            StatusCode::TOO_MANY_REQUESTS,
            "busy",
            "Подождите перед следующей попыткой",
        );
    };
    tokio::task::spawn_blocking(move || {
        let _permit = permit;
        let admin = &app.admin;
        let mut credential = admin.credential.lock().unwrap();
        // A concurrent password rotation may have revoked this session while queued.
        if !admin.mutation_allowed(&headers) {
            return unauthorized();
        }
        let mut throttle = admin.throttle.lock().unwrap();
        if let Some(seconds) = throttle.retry_after(Instant::now()) {
            return throttled(seconds);
        }
        drop(throttle);
        let matches = credential.matches(&input.current_password);
        let mut throttle = admin.throttle.lock().unwrap();
        if !matches {
            throttle.failed(Instant::now());
            return error(
                StatusCode::FORBIDDEN,
                "wrong_current_password",
                "Текущий пароль неверен",
            );
        }
        drop(throttle);
        let mut next = Credential::new(&input.new_password);
        if let Err(e) = app
            .db
            .save_admin_password(&next.salt, &next.hash, credential.revision)
        {
            tracing::error!(event="password_save_failed",error=%e);
            return error(
                StatusCode::CONFLICT,
                "credentials_conflict",
                "Не удалось сохранить пароль. Обновите страницу и повторите вход",
            );
        }
        next.revision = credential.revision + 1;
        *credential = next;
        admin.sessions.lock().unwrap().clear();
        admin.throttle.lock().unwrap().clear();
        let mut response = Json(json!({"changed":true,"reauthenticate":true})).into_response();
        response
            .headers_mut()
            .insert(header::SET_COOKIE, admin.cookie("", 0));
        response
    })
    .await
    .unwrap_or_else(|_| {
        error(
            StatusCode::SERVICE_UNAVAILABLE,
            "auth",
            "Не удалось изменить пароль",
        )
    })
}

#[cfg(test)]
mod throttle_tests {
    use super::*;
    #[test]
    fn bounded_backoff_expires_and_blocked_requests_do_not_extend_it() {
        let mut throttle = LoginThrottle::default();
        let mut now = Instant::now();
        for seconds in [60, 120, 240, 480, 900, 900] {
            for _ in 0..4 {
                assert_eq!(throttle.retry_after(now), None);
                throttle.failed(now);
            }
            assert_eq!(throttle.retry_after(now), None);
            throttle.failed(now);
            assert_eq!(throttle.retry_after(now), Some(seconds));
            assert_eq!(
                throttle.retry_after(now + Duration::from_millis(1)),
                Some(seconds)
            );
            assert_eq!(
                throttle.retry_after(now + Duration::from_secs(seconds - 1)),
                Some(1)
            );
            now += Duration::from_secs(seconds);
            assert_eq!(throttle.retry_after(now), None);
        }
        throttle.clear();
        for _ in 0..5 {
            throttle.failed(now);
        }
        assert_eq!(throttle.retry_after(now), Some(60));
        assert_eq!(throttle.retry_after(now + FAILURE_WINDOW), None);
        for _ in 0..5 {
            throttle.failed(now + FAILURE_WINDOW);
        }
        assert_eq!(throttle.retry_after(now + FAILURE_WINDOW), Some(60));
    }
    #[test]
    fn throttled_response_has_machine_readable_retry_header() {
        let response = throttled(120);
        assert_eq!(response.status(), StatusCode::TOO_MANY_REQUESTS);
        assert_eq!(response.headers()[header::RETRY_AFTER], "120");
        assert!(response.headers().get(header::SET_COOKIE).is_none());
    }
}
