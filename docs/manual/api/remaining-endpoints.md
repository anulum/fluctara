# Additional API Domains

This page covers API endpoints for domains not detailed in their own reference pages. All follow the same REST conventions: JSON request/response, Pydantic validation, `/api/v1/` prefix.

## Collaboration & Messaging

**Module:** `src/fluctara/api/v1/collab.py` **Prefix:** `/api/v1/collab` — 25 endpoints

| Method | Path                                          | Description                              |
|--------|-----------------------------------------------|------------------------------------------|
| POST   | `/channels`                                   | Create a new channel (`ChannelRequest`)  |
| GET    | `/channels`                                   | List all channels                        |
| GET    | `/channels/{channel_id}`                      | Get channel details                      |
| POST   | `/channels/{channel_id}/join`                 | Join a channel                           |
| POST   | `/channels/{channel_id}/leave`                | Leave a channel                          |
| POST   | `/channels/{channel_id}/archive`              | Archive a channel                        |
| PATCH  | `/channels/{channel_id}/topic`                | Update channel topic                     |
| POST   | `/messages`                                   | Send a message (`MessageRequest`)        |
| PATCH  | `/messages/{message_id}`                      | Edit a message                           |
| DELETE | `/messages/{message_id}`                      | Delete a message                         |
| GET    | `/channels/{channel_id}/messages`             | List messages in channel                 |
| POST   | `/messages/{message_id}/reactions`            | Add reaction (`ReactionRequest`)         |
| DELETE | `/messages/{message_id}/reactions`            | Remove reaction                          |
| POST   | `/messages/{message_id}/pin`                  | Pin a message                            |
| POST   | `/messages/{message_id}/unpin`                | Unpin a message                          |
| GET    | `/search`                                     | Search messages across channels          |
| POST   | `/presence`                                   | Update user presence (`PresenceRequest`) |
| GET    | `/presence/{user_id}`                         | Get user presence status                 |
| GET    | `/presence`                                   | List all presence statuses               |
| POST   | `/channels/{channel_id}/typing`               | Set typing indicator                     |
| DELETE | `/channels/{channel_id}/typing`               | Clear typing indicator                   |
| GET    | `/channels/{channel_id}/typing`               | Get typing users in channel              |
| POST   | `/notifications/prefs`                        | Set notification preference for channel  |
| GET    | `/notifications/prefs/{user_id}/{channel_id}` | Get notification preference              |
| GET    | `/notifications/prefs/{user_id}`              | List all notification preferences        |

## fNIRS (Functional Near-Infrared Spectroscopy)

**Module:** `src/fluctara/api/v1/fnirs.py` **Prefix:** `/api/v1/fnirs` — 24 endpoints

| Method | Path                               | Description                                           |
|--------|------------------------------------|-------------------------------------------------------|
| POST   | `/device/connect`                  | Connect fNIRS device (`ConnectDeviceRequest`)         |
| DELETE | `/device/{device_id}/disconnect`   | Disconnect device                                     |
| GET    | `/device/{device_id}/status`       | Device status                                         |
| GET    | `/device/list`                     | List connected devices                                |
| GET    | `/device/supported`                | List supported fNIRS devices                          |
| POST   | `/session/start`                   | Start fNIRS session (`StartSessionRequest`)           |
| POST   | `/session/{session_id}/stop`       | Stop session                                          |
| GET    | `/session/{session_id}`            | Get session details                                   |
| GET    | `/session/active`                  | List active sessions                                  |
| POST   | `/analyze/hemodynamics`            | Analyse hemodynamic response (`HemodynamicsRequest`)  |
| POST   | `/analyze/signal-quality`          | Assess signal quality (`SignalQualityRequest`)        |
| POST   | `/analyze/activation`              | Cortical activation analysis (`ActivationRequest`)    |
| POST   | `/analyze/laterality`              | Hemispheric laterality index (`LateralityRequest`)    |
| POST   | `/training/start`                  | Start neurofeedback training (`StartTrainingRequest`) |
| POST   | `/training/{training_id}/feedback` | Process training feedback (`FeedbackRequest`)         |
| POST   | `/training/{training_id}/end`      | End training session                                  |
| GET    | `/protocols`                       | List fNIRS protocols                                  |
| GET    | `/protocols/{protocol_id}`         | Get protocol details                                  |
| POST   | `/fusion/analyze`                  | Multimodal data fusion (`FusionRequest`)              |
| POST   | `/fusion/validate`                 | Validate fusion pipeline (`FusionRequest`)            |
| POST   | `/mapping/activation`              | Create activation map (`ActivationMapRequest`)        |
| POST   | `/mapping/heatmap`                 | Create heatmap visualisation (`HeatmapRequest`)       |
| GET    | `/regions`                         | List brain regions of interest                        |
| GET    | `/info`                            | fNIRS system information                              |

## Therapy Frameworks

**Module:** `src/fluctara/api/v1/therapy.py` **Prefix:** `/api/v1/therapy` — 24 endpoints

Supports six evidence-based therapy frameworks: CBT (Cognitive Behavioural Therapy), ACT (Acceptance and Commitment Therapy), DBT (Dialectical Behaviour Therapy), MI (Motivational Interviewing), MBCT (Mindfulness-Based Cognitive Therapy), and SF (Solution-Focused Therapy).

| Method | Path                                        | Description                                    |
|--------|---------------------------------------------|------------------------------------------------|
| GET    | `/frameworks`                               | List available therapy frameworks              |
| GET    | `/frameworks/{framework}`                   | Get framework details and techniques           |
| POST   | `/interventions`                            | Create an intervention (`InterventionRequest`) |
| GET    | `/interventions`                            | List interventions                             |
| GET    | `/interventions/{intervention_id}`          | Get intervention details                       |
| POST   | `/interventions/{intervention_id}/complete` | Mark intervention complete                     |
| POST   | `/sessions`                                 | Create therapy session (`SessionRequest`)      |
| GET    | `/sessions`                                 | List sessions                                  |
| GET    | `/sessions/{session_id}`                    | Get session details                            |
| POST   | `/sessions/{session_id}/notes`              | Add session notes (`NotesRequest`)             |
| POST   | `/sessions/{session_id}/homework`           | Assign homework (`HomeworkRequest`)            |
| POST   | `/treatment-plans`                          | Create treatment plan (`TreatmentPlanRequest`) |
| GET    | `/treatment-plans`                          | List treatment plans                           |
| GET    | `/treatment-plans/{plan_id}`                | Get plan details                               |
| POST   | `/goals`                                    | Set therapy goal (`GoalRequest`)               |
| GET    | `/goals/{user_id}`                          | List user's therapy goals                      |
| PATCH  | `/goals/{goal_id}`                          | Update goal progress                           |
| POST   | `/mood`                                     | Record mood entry (`MoodRequest`)              |
| GET    | `/mood/{user_id}`                           | List mood entries                              |
| GET    | `/mood/{user_id}/trends`                    | Mood trend analysis                            |
| POST   | `/thought-records`                          | CBT thought record (`ThoughtRecordRequest`)    |
| GET    | `/thought-records/{user_id}`                | List thought records                           |
| POST   | `/exercises`                                | Assign exercise (`ExerciseRequest`)            |
| GET    | `/exercises/{user_id}`                      | List assigned exercises                        |

## Content Library

**Module:** `src/fluctara/api/v1/content.py` **Prefix:** `/api/v1/content` — 14 endpoints

| Method | Path                                        | Description                                            |
|--------|---------------------------------------------|--------------------------------------------------------|
| GET    | `/items`                                    | List content items (guided sessions, articles, videos) |
| GET    | `/items/{content_id}`                       | Get content details                                    |
| GET    | `/categories`                               | List content categories                                |
| GET    | `/featured`                                 | Get featured content                                   |
| POST   | `/items/{content_id}/rate`                  | Rate content (`RateRequest`)                           |
| POST   | `/play`                                     | Record content play event (`PlayRequest`)              |
| GET    | `/history/{user_id}`                        | User's content history                                 |
| POST   | `/favorites/{user_id}/{content_id}`         | Add to favourites                                      |
| GET    | `/favorites/{user_id}`                      | List favourites                                        |
| GET    | `/recommendations/{user_id}`                | Personalised content recommendations                   |
| POST   | `/playlists`                                | Create playlist (`PlaylistRequest`)                    |
| GET    | `/playlists`                                | List playlists                                         |
| GET    | `/playlists/{playlist_id}`                  | Get playlist details                                   |
| POST   | `/playlists/{playlist_id}/add/{content_id}` | Add item to playlist                                   |

## Cymatics & Visualisation

**Module:** `src/fluctara/api/v1/cymatics.py` **Prefix:** `/api/v1/cymatics` — 7 endpoints

| Method | Path            | Description                                                        |
|--------|-----------------|--------------------------------------------------------------------|
| POST   | `/chladni`      | Generate Chladni plate pattern (`ChladniRequest`: m, n, frequency) |
| POST   | `/faraday`      | Generate Faraday wave pattern                                      |
| POST   | `/lissajous`    | Generate Lissajous curve (`LissajousRequest`: f_x, f_y, phase)     |
| POST   | `/oscilloscope` | Generate oscilloscope trace (`OscilloscopeRequest`)                |
| POST   | `/spectrum`     | Generate frequency spectrum (`SpectrumRequest`)                    |
| GET    | `/scpn/{layer}` | Get SCPN-mapped cymatics pattern for a specific layer              |
| GET    | `/types`        | List available pattern types                                       |

## Cross-Modal Synchronisation

**Module:** `src/fluctara/api/v1/crossmodal.py` **Prefix:** `/api/v1/crossmodal` — 10 endpoints

| Method | Path                     | Description                                              |
|--------|--------------------------|----------------------------------------------------------|
| POST   | `/register`              | Register a modality (auditory, visual, haptic)           |
| POST   | `/master`                | Set the master clock modality                            |
| POST   | `/update`                | Update phase for a modality                              |
| POST   | `/tick`                  | Advance synchronisation by one tick                      |
| GET    | `/state`                 | Get current synchronisation state                        |
| POST   | `/pattern`               | Apply a named synchronisation pattern                    |
| GET    | `/patterns`              | List available patterns                                  |
| GET    | `/frequencies/schumann`  | Get Schumann resonance frequencies (7.83 Hz + harmonics) |
| GET    | `/frequencies/solfeggio` | Get Solfeggio frequencies                                |
| GET    | `/frequencies/golden`    | Get golden ratio frequency relationships                 |

## Cosmic & Space Weather

**Module:** `src/fluctara/api/v1/cosmic.py` **Prefix:** `/api/v1/cosmic` — 8 endpoints

| Method | Path                 | Description                                    |
|--------|----------------------|------------------------------------------------|
| GET    | `/bodies`            | List celestial bodies                          |
| GET    | `/bodies/{name}`     | Get body details (position, frequency mapping) |
| GET    | `/alignments`        | Current planetary alignments                   |
| GET    | `/frequencies`       | Cosmic frequency mappings                      |
| GET    | `/pulsars/brainwave` | Pulsar-brainwave correlations                  |
| POST   | `/chart`             | Calculate astrological chart (`ChartRequest`)  |
| GET    | `/positions`         | Current planetary positions                    |
| GET    | `/fixed-stars`       | Fixed star conjunctions                        |

**Module:** `src/fluctara/api/v1/spaceweather.py` **Prefix:** `/api/v1/spaceweather` — 2 endpoints

| Method | Path              | Description                                                                            |
|--------|-------------------|----------------------------------------------------------------------------------------|
| GET    | `/current`        | Current space weather data (Kp index, solar wind, Schumann resonance, cosmic ray flux) |
| GET    | `/recommendation` | Session recommendations based on current conditions                                    |

## Additional Domains

The following domains also expose REST endpoints. Each follows the standard engine pattern with full CRUD operations:

| Domain           | Count | Key endpoints                                                      |
|------------------|-------|--------------------------------------------------------------------|
| Expansion        | 9     | Protocol listing, session start/stop, pain/anxiety recording       |
| Global Expansion | 19    | Regional compliance, regulatory frameworks, partner certification  |
| Hub              | 9     | Partner registration, webhooks, protocol templates                 |
| i18n             | 15    | Language management, translations, accessibility (ARIA, contrast)  |
| Immersive        | 8     | Noise generation, spatial compute, journey management              |
| Mobile           | 10    | Device registration, push tokens, sync queue, HealthKit/Google Fit |
| Onboarding       | 4     | User onboarding flow, goals, contraindications                     |
| Presets          | 6     | User protocol presets (CRUD + search)                              |
| Profile I/O      | 3     | User data export/import                                            |
| Protocol Gen     | 12    | Dynamic protocol synthesis and optimisation                        |
| SDK              | 21    | Third-party SDK integration, API keys, webhooks                    |
| Sync             | 7     | Cross-device session synchronisation                               |
| Voice / VoiceAI  | 13    | Voice analysis, synthesis, AI voice features                       |
| WebXR            | 17    | VR/AR/MR session management, spatial audio, environments           |
| WellnessAI       | 18    | Wellness recommendations, activity tracking, coaching              |
