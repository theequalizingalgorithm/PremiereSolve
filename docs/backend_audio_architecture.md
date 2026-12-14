PREMIERESOLVE
BACKEND AUDIO ARCHITECTURE AND BIDIRECTIONAL
NATIVE PROJECT CONVERSION REQUIREMENTS

============================================================
1. THE CORE ENGINEERING PROBLEM
============================================================

PremiereSolve is not simply converting the syntax of one
project file into the syntax of another.

It is translating the relationships that allow two different
nonlinear editing applications to reproduce the same
editorial decisions.

The applications have different approaches to:

- Source media representation
- Audio channel interpretation
- Audio/video synchronization
- Multicam organization
- Audio inheritance
- Sequence and timeline nesting
- Audio channel selection
- Audio output routing
- Media metadata propagation
- Editorial instance overrides
- Audio processing

The most significant audio conversion problem is that
Premiere can expose audio through the outputs of a nested
source sequence, while Resolve can expose audio through
the underlying source channels of a native multicam.

An output channel is not necessarily a physical channel.

A sequence track is not necessarily a source channel.

A multicam angle is not necessarily an audio channel.

A synchronized clip is not necessarily a multicam.

These distinctions must be maintained throughout the reader,
intermediate representation and writer.

The goal is functional native equivalence, not structural
imitation of the original application's file format.


============================================================
2. WHY PREMIERESOLVE NEEDS A RELATIONAL BACKEND
============================================================

A conventional timeline converter might extract:

- File path
- Clip name
- Timeline position
- Duration
- Source in point
- Source out point
- Track number

This is sufficient for many simple editorial sequences.

It is insufficient for native multicam conversion.

A multicam audio instance may depend on several layers of
project objects before reaching the physical recording.

Example Premiere relationship:

Editorial audio clip
    -> Nested source sequence
    -> Selected sequence output channel
    -> Internal sequence audio track
    -> Internal audio clip
    -> Logical audio component
    -> Physical WAV channel
    -> Original WAV file

Example Resolve relationship:

Editorial multicam audio clip
    -> Multicam source object
    -> Selected audio angle or reference audio
    -> Synchronized Media Pool source
    -> Logical audio configuration
    -> Physical WAV channel
    -> Original WAV file

Both relationships may ultimately retrieve the same
microphone signal.

However, their intermediate objects are different.

PremiereSolve must be able to traverse both relationships
in their entirety.

The source reader must resolve what the original
application is actually playing.

The destination writer must construct the native
relationships required for the destination application
to play the equivalent signal.

Copying an audio clip from one timeline structure into
another does not accomplish this.


============================================================
3. RECOMMENDED BACKEND ARCHITECTURE
============================================================

The conversion pipeline should conceptually operate as:

INPUT PROJECT
    |
    v
NATIVE FORMAT READER
    |
    v
NATIVE OBJECT AND REFERENCE GRAPH
    |
    v
SEMANTIC NORMALIZATION
    |
    v
APPLICATION-INDEPENDENT PROJECT REPRESENTATION
    |
    v
DESTINATION REPRESENTATION PLANNER
    |
    v
DESTINATION NATIVE WRITER
    |
    v
STRUCTURAL AND FUNCTIONAL VALIDATION
    |
    v
OUTPUT PROJECT

PremiereSolve needs four primary native format components:

1. Premiere Reader
2. Premiere Writer
3. Resolve Reader
4. Resolve Writer

It also needs a shared semantic layer capable of
representing editorial relationships without assuming
that Premiere or Resolve's organization is universal.

The Premiere Reader should understand Premiere.

The Resolve Reader should understand Resolve.

The Premiere Writer should construct valid Premiere
objects and relationships.

The Resolve Writer should construct valid Resolve
objects and relationships.

The intermediate representation should communicate
what those relationships mean.

The destination representation planner should determine
which native architecture most accurately preserves
the source behavior.

The native writers should not be responsible for guessing
the meaning of unresolved source data.

The readers should not discard information merely because
the other application represents it differently.

The planner must identify unsupported or non-equivalent
relationships before serialization.


============================================================
4. PHYSICAL MEDIA IDENTITY
============================================================

USER-SIDE DYNAMIC:

A production WAV containing 12 or 24 physical audio
channels is still one physical media file.

An editor can use individual channels from that recording
without creating separate physical audio files.

BACKEND CHALLENGE:

Premiere and Resolve may create several project-level
objects referring to the same physical media asset.

A logical source clip, a multicam component and an
editorial instance are not necessarily separate files.

The backend must distinguish:

- Physical media identity
- Project-level source identity
- Logical audio component identity
- Multicam source identity
- Editorial clip instance identity

Example:

Physical media:

    3A-002.wav

Project-level references:

    Source clip A
    Source clip B
    Multicam production audio
    Direct editorial audio

Individual editorial instances:

    Instance 1 uses physical channel 4.
    Instance 2 uses physical channel 7.
    Instance 3 uses physical channel 4.
    Instance 4 uses physical channel 8.

All of these can refer to the same physical recording.

PREMIERE READER REQUIREMENT:

Identify when separate source clip objects refer to the
same physical media.

Preserve their independent interpretation and settings
without treating them as separate physical files.

RESOLVE READER REQUIREMENT:

Identify Media Pool source objects, synchronized audio
associations and multicam references that ultimately
refer to the same recording.

WRITER REQUIREMENT IN BOTH DIRECTIONS:

Preserve the original physical media identity.

Create distinct logical references only when the target
application requires them or the source project contains
meaningful independent source interpretations.

Do not create new physical WAV files.

Do not invent per-microphone file paths.

Do not unnecessarily duplicate Media Pool objects.

Do not deduplicate legitimate logical source objects
if they contain different interpretations.

Preserve shared media identity and independent
editorial usage simultaneously.


============================================================
5. PHYSICAL CHANNELS VS. LOGICAL CHANNELS
============================================================

USER-SIDE DYNAMIC:

Premiere's Modify Audio Channels and Resolve's Clip
Attributes allow users to interpret recorded audio
channels differently.

Example:

Original WAV:

    Physical channel 1 = Mix Left
    Physical channel 2 = Mix Right
    Physical channel 3 = Boom
    Physical channel 4 = Host Lav
    Physical channel 5 = Guest Lav

A user can create a mono audio interpretation using
physical channel 5.

The resulting logical audio component may be numbered 1.

Logical channel 1 is therefore physical channel 5.

BACKEND CHALLENGE:

The same integer can represent several different
channel namespaces.

For example:

    Physical channel 5
    Logical clip channel 1
    Multicam audio component 3
    Sequence output 2
    Editorial track A7
    Bus output channel 1

None of these indexes should automatically be treated
as equivalent.

A converter that simply copies channel index 1 can
select the wrong microphone.

READER REQUIREMENT:

Extract the actual mapping between logical channels
and physical media channels.

Preserve the scope of the mapping:

- Source-level interpretation
- Multicam-level configuration
- Editorial-instance override
- Sequence output assignment

INTERMEDIATE REPRESENTATION:

Each channel reference should identify:

    media_asset_id
    audio_stream_id
    physical_channel_index
    logical_component_id
    logical_channel_index
    channel_format
    mapping_scope

Indexes should have clearly defined internal conventions.

Translate zero-based and one-based indexes at each native
reader/writer boundary rather than inconsistently
throughout the application.

WRITER REQUIREMENT:

Construct the destination's logical audio configuration
so it retrieves the original physical signal.

Preserve the intended mono, stereo or multichannel
interpretation.

A successful channel conversion preserves the signal,
not merely the channel number.


============================================================
6. SOURCE-LEVEL AUDIO SYNCHRONIZATION
============================================================

USER-SIDE DYNAMIC:

Resolve allows the user to synchronize an external
audio recording directly to a Media Pool video source.

The resulting video source can subsequently behave
as an audiovisual source containing associated
production audio.

Premiere's common multicam workflow instead places
independent camera and audio sources within a
synchronized source sequence.

Premiere also supports merged clips, which must be
handled as a distinct source representation.

BACKEND CHALLENGE:

A Premiere multicam can establish synchronization
without storing the relationship in the same form
that a Resolve synchronized Media Pool source uses.

Premiere example:

    Camera A starts at multicam position 10.
    External WAV starts at multicam position 0.

The two clips are synchronized by their placement
inside the source sequence.

Resolve source-sync example:

    Camera A has an associated external WAV.
    Camera source time 0 corresponds to WAV time 10.

The same temporal relationship can be expressed
through different project structures.

PREMIERE TO RESOLVE:

The reader must derive the resolved synchronization
relationship from Premiere's actual source placements,
source trims and timebases.

The Resolve writer can then reproduce the relationship
through either:

A. A native Media Pool audio association.

B. An independently synchronized audio-only
   multicam angle.

C. A reference audio configuration.

D. Another native representation capable of preserving
   the original behavior.

The correct choice depends on the original project.

Source-level synchronization should not be invented
when independent reference audio is sufficient.

However, when the desired Resolve architecture depends
on synchronized Media Pool sources, that association
must be established correctly before dependent multicam
audio structures are constructed.

RESOLVE TO PREMIERE:

The reader must resolve which external recording
belongs to each synchronized video source.

The Premiere writer can recreate the corresponding
external audio placement inside a source sequence,
or use another appropriate native representation.

It must not assume that the associated external
audio physically exists inside the camera file.

The source audio relationship must be translated
explicitly.


============================================================
7. SYNCHRONIZATION IS A REUSABLE RELATIONSHIP
============================================================

Synchronization should exist independently of
multicam organization in the intermediate model.

A synchronized video source may be:

- Inserted directly into an editorial timeline.
- Used inside multicam A.
- Used inside multicam B.
- Used inside an ordinary nested sequence.
- Used in a selects timeline.

The audio association may be shared across all of
these uses.

Alternatively, the same source recording might be
aligned differently inside a particular sequence
because the editor made a deliberate adjustment.

The backend must distinguish reusable source-level
synchronization from container-specific alignment.

Recommended conceptual representation:

    AudioSyncAssociation:
        association_id
        video_source_id
        audio_source_id
        temporal_mapping
        valid_source_ranges
        audio_channel_mapping
        embedded_audio_policy
        synchronization_scope

Do not make the multicam object the sole owner of
every audio synchronization relationship.

Do not globally apply a multicam-specific audio
adjustment to every use of the underlying camera.

Both application-specific readers should preserve
the scope at which synchronization was established.


============================================================
8. REPLACE VS. RETAIN EMBEDDED AUDIO
============================================================

USER-SIDE DYNAMIC:

Resolve allows externally synchronized audio to replace
the camera's exposed embedded audio or be retained
alongside it.

Example:

Original camera:

    Embedded channel 1 = Scratch Left
    Embedded channel 2 = Scratch Right

External WAV:

    Physical channel 1 = Boom
    Physical channel 2 = Host Lav

The resulting source can expose:

    Boom
    Host Lav

Or:

    Scratch Left
    Scratch Right
    Boom
    Host Lav

BACKEND CHALLENGE:

The effective audio channels of the synchronized
source may refer to more than one physical file.

A source with four exposed audio channels does
not necessarily contain four channels in its
original camera media.

Example mapping:

    Logical channel 1 -> Camera.mov, physical channel 1
    Logical channel 2 -> Camera.mov, physical channel 2
    Logical channel 3 -> Audio.wav, physical channel 1
    Logical channel 4 -> Audio.wav, physical channel 2

A naive converter might try to read physical
channel 4 from Camera.mov.

That channel does not exist.

READER REQUIREMENT:

Resolve each exposed audio channel to the physical
media asset that actually contains the signal.

WRITER REQUIREMENT:

Create the corresponding combined source interpretation
or independent source sequence audio components.

Preserve whether original camera audio is available,
muted, replaced or independently exposed.

Do not confuse retained scratch audio with active
production audio.

Do not make the camera scratch audio audible simply
because it exists in the underlying source.


============================================================
9. TIMEBASES, OFFSETS AND AUDIO PRECISION
============================================================

USER-SIDE DYNAMIC:

Editors can synchronize footage using timecode,
waveforms, markers or manual adjustments.

Once synchronization has been established, the editor
expects subsequent multicam cuts to preserve it.

BACKEND CHALLENGE:

Different applications and project formats can represent
time using different native units.

Potential representations include:

- Frame counts
- Integer ticks
- Audio sample positions
- Rational time values
- Source-relative offsets
- Sequence-relative offsets
- Absolute timecode references

The backend must normalize these values without losing
the original temporal relationship.

Example:

Camera starts at 10:00:05.

WAV starts at 10:00:00.

Camera's first frame corresponds to five seconds into
the WAV.

If the source sequence is subsequently trimmed, the
relationship must still retrieve the correct audio.

A five-second source offset at 48 kHz corresponds to:

    240,000 audio samples.

That offset should not disappear because the camera
was placed at a different editorial timeline position.

For a simple forward-playback source relationship:

    source_time =
        source_in + elapsed_timeline_time

For synchronized external audio:

    audio_source_time =
        mapped_camera_source_time + audio_offset

The sign convention and origins must be explicitly
defined by the intermediate representation.

The native reader must account for how its respective
format stores those values.

The native writer must convert them back using the
destination format's conventions.

Real projects also require:

- Drop-frame timecode handling.
- Nonzero timeline start timecode.
- Different source frame rates.
- Audio subframe timing.
- Source trims.
- Gaps.
- Camera restarts.
- Multiple recordings.
- Retiming.
- Reverse playback.
- Explicit manual sync corrections.

Use rational or exact integer representations where
possible.

Do not repeatedly round audio positions to video frames.

Do not automatically re-synchronize the original footage
during conversion when the source project already
contains authoritative synchronization decisions.

The input project should determine editorial alignment.


============================================================
10. MULTICAM OBJECTS VS. ORDINARY NESTED OBJECTS
============================================================

USER-SIDE DYNAMIC:

A Premiere multicam source sequence can be opened
as a timeline and inspected like a sequence.

However, its use as a multicam provides additional
angle-switching behavior.

Resolve similarly allows a native multicam to be
opened and inspected internally.

BACKEND CHALLENGE:

An ordinary nested sequence and a native multicam
can contain almost identical visible arrangements.

For example:

    V3 = Camera C
    V2 = Camera B
    V1 = Camera A
    A1 = Production audio

But they are not functionally equivalent.

The native object must communicate:

- Multicam identity
- Angle membership
- Angle ordering
- Source coverage
- Audio configuration
- Camera selection behavior
- Audio selection behavior
- Parent editorial references

The converter must preserve the semantic object type.

Creating a timeline with synchronized clips does not
automatically create a native multicam.

Creating a compound clip does not automatically
provide native multicam angle switching.

Naming a nested sequence "Multicam" does not prove
that it is multicam-enabled.

READER REQUIREMENT:

Identify native multicam usage and configuration
rather than relying on sequence names alone.

WRITER REQUIREMENT:

Construct the actual destination multicam structure
and every dependency required for native playback
and angle switching.

Do not silently flatten multicams.

Do not substitute compound clips for multicam clips.

Do not confuse the multicam's internal timeline with
the editorial timeline that references the multicam.


============================================================
11. PREMIERE'S CAMERA 1 AUDIO CONFIGURATION
============================================================

USER-SIDE DYNAMIC:

Premiere's Camera 1 configuration allows the editor
to switch video while retaining a fixed audio
arrangement.

When separate production audio is included, Premiere
can prioritize it over the linked camera audio.

Premiere configures independent sequence outputs
for the active source channels.

BACKEND CHALLENGE:

The selected audio signal may be accessible through
a sequence output rather than through the camera's
physical source channels.

Example:

    WAV physical channel 8
        -> Source sequence track A3
        -> Sequence output 2
        -> Editorial audio component 2

A naive Resolve writer may translate output 2 into
physical source channel 2.

That would select the wrong microphone.

PREMIERE TO RESOLVE:

Trace the sequence output back to its actual source.

If the fixed production audio comes from one
suitable independent recording, Resolve Reference
Audio may be an appropriate representation.

If the production audio is associated with a
particular synchronized camera, that source's
audio configuration may be appropriate instead.

If several sources contribute to the fixed audio
arrangement, the writer must preserve that more
complex routing.

Do not automatically choose Reference Audio solely
because the Premiere mode is Camera 1.

RESOLVE TO PREMIERE:

For a Resolve multicam using fixed reference audio,
a Premiere Camera 1-style configuration can often
reproduce the same editorial behavior.

The writer must explicitly configure the nested
source sequence's audio output assignments.

It is not sufficient to place the recording on A1.

The parent sequence must be able to retrieve the
appropriate audio outputs.


============================================================
12. PREMIERE'S ALL CAMERAS AUDIO CONFIGURATION
============================================================

USER-SIDE DYNAMIC:

Premiere's All Cameras setting exposes audio from
multiple selected sources while video remains
multicam-switchable.

BACKEND CHALLENGE:

Several physical audio recordings may contribute
independent signals to the source sequence.

Example:

    Camera A:
        4 audio channels.

    Camera B:
        2 audio channels.

    External recorder:
        12 audio channels.

The source sequence may expose 18 channels,
subject to the actual configuration.

These signals originate from multiple physical
media assets.

PREMIERE TO RESOLVE:

Resolve 21's All Angles configuration may offer
a useful native representation.

However, it must preserve:

- Actual source identity.
- Individual source-channel mappings.
- Channel availability.
- Channel ordering.
- Muting.
- Routing.
- Editorial selections.

For older Resolve versions, another verified
native representation may be required.

Resolve 20 must not receive an unsupported Resolve
21 audio configuration.

RESOLVE TO PREMIERE:

Translate the independently available signals into
the appropriate source sequence tracks and outputs.

Do not combine the audio sources into one stereo
mix unless the source project actually does so.

The backend should preserve the distinction between
a signal being available and a signal being audible.


============================================================
13. PREMIERE'S SWITCH AUDIO CONFIGURATION
============================================================

USER-SIDE DYNAMIC:

Premiere can create multicams in which the active
audio changes along with the selected camera.

This mode can use adaptive multichannel audio.

BACKEND CHALLENGE:

The active audio source becomes dependent on
multicam angle selection.

For example:

    Segment 1:
        Video angle = Camera A
        Audio source = Camera A

    Segment 2:
        Video angle = Camera B
        Audio source = Camera B

However, the source channels exposed by Camera A
may differ from those exposed by Camera B.

Camera A may contain two channels.

Camera B may contain four channels.

The same logical audio component can therefore
resolve to different physical recordings and
channels depending on the selected angle.

READER REQUIREMENT:

Resolve the selected audio angle for every relevant
editorial instance.

Determine the channel configuration of that angle.

Preserve any independent audio selection when
the editor changes audio separately from video.

WRITER REQUIREMENT:

Construct the target's equivalent angle-dependent
audio behavior.

Do not assume all multicams use fixed audio.

Do not apply audio-follows-video globally simply
because one multicam was created with switchable audio.

The backend should separately preserve:

    Video angle selection.
    Audio angle selection.
    Audio channel selection.
    Supported switching configuration.

Also distinguish existing editorial choices from
application-level UI preferences governing future cuts.


============================================================
14. PREMIERE SEQUENCE OUTPUT ROUTING
============================================================

This is one of the most important Premiere-specific
backend requirements.

An editorial audio clip referencing a multicam
source sequence may retrieve a sequence output.

That output may originate from a physical recording
through several intermediate relationships.

Example:

    Physical WAV channel 11
        -> Logical source component 2
        -> Audio track A6
        -> Source sequence output 4
        -> Nested editorial component
        -> Editorial track A2

The converter must trace the entire signal path.

A track number does not identify a physical channel.

An output number does not identify a microphone.

Multiple audio tracks may contribute to one output.

One track may contribute to multiple outputs.

An output may contain processing or a mixture of
several signals.

The Premiere Reader therefore needs to understand:

- Source sequence audio tracks.
- Track formats.
- Clip channel mappings.
- Track routing.
- Output channel assignments.
- Submix relationships.
- Muting and enable states.
- Panning.
- Gain.
- Audio processing.
- Nested sequence output configuration.

The intermediate model must represent these
relationships without prematurely reducing them
to physical channel indexes.

For a direct, unprocessed one-to-one route:

    Sequence output 4 -> WAV physical channel 11

Resolve can potentially reproduce that route
through native source-channel selection.

For a processed composite route:

    Sequence output 4 =
        Boom microphone
        + Host microphone
        + Processing

There is no single physical source channel that
represents the entire output.

PremiereSolve must retain the routing graph and
reconstruct an equivalent native processing
structure where possible.

Do not select one of the contributing channels
arbitrarily.

Do not claim exact native equivalence if the target
cannot reproduce the original combination.


============================================================
15. RESOLVE'S SOURCE AUDIO CHANNELS MODE
============================================================

USER-SIDE DYNAMIC:

Resolve 19.1 introduced improved native access to
individual audio channels within a multicam source.

The editor can use compatible mono timeline audio
components and select alternative underlying channels.

BACKEND CHALLENGE:

The Resolve writer must create a multicam structure
that preserves access to the underlying source
audio configuration.

The multicam cannot merely expose a collection
of unrelated synthetic outputs if the intended
workflow requires access to its underlying recording.

Conceptual relationship:

    Editorial audio instance
        -> Native multicam
        -> Audio angle
        -> Underlying source
        -> Source audio channel

Each relationship must resolve correctly.

The writer must preserve:

- Multicam audio configuration.
- Underlying angle source identity.
- Source-channel availability.
- Logical channel interpretation.
- Physical channel mapping.
- Editorial channel selection.
- Appropriate destination track format.

If the source recording contains 12 eligible mono
channels, the editorial instance should retain
access to those channels where supported.

The writer should not create a multicam containing
only the microphone currently selected in the
original editorial timeline.

That would preserve playback but remove future
editorial flexibility.

Preserve both:

    The active selection.

    The set of available alternative selections.

These are two distinct backend requirements.


============================================================
16. RESOLVE'S REFERENCE AUDIO MODE
============================================================

USER-SIDE DYNAMIC:

Resolve 20 introduced a dedicated fixed reference
audio configuration for multicams.

The reference can be established from an audio-only
angle or the first angle when no audio-only angle
is available.

The editor can change video independently while
retaining the production sound.

BACKEND CHALLENGE:

Reference audio is a relationship between the
multicam and a designated audio source.

It is not equivalent to duplicating the same WAV
inside every video angle.

Example:

    Multicam:
        Video angle 1 = Camera A
        Video angle 2 = Camera B
        Video angle 3 = Camera C

    Reference audio:
        Audio.wav

    Available channels:
        1 through 12

    Editorial instance:
        Selected video angle = 3
        Selected reference channel = 7

The reader must recognize that Camera C does not
necessarily contain the active audio.

The reference source must be resolved independently.

PREMIERE TO RESOLVE:

A Premiere multicam containing fixed production
audio can potentially be translated into this
architecture.

The writer must establish the reference audio's
identity, timing and channel configuration.

It must reproduce all required source selections
and not merely designate the correct WAV.

RESOLVE TO PREMIERE:

Translate the reference relationship into a suitable
fixed audio structure inside the Premiere multicam
source sequence.

Expose the required independent channels through
appropriate sequence outputs or other native
Premiere representations.

Preserve the reference audio behavior rather than
attempting to reproduce a Resolve-specific UI mode
that Premiere does not implement identically.


============================================================
17. ADAPTIVE AUDIO VS. INDEPENDENT MONO AUDIO
============================================================

USER-SIDE DYNAMIC:

An adaptive audio component can contain several
independent audio channels.

A mono component exposes one channel.

A stereo component exposes two channels in a
stereo interpretation.

BACKEND CHALLENGE:

These formats are not interchangeable even when
they reference the same media.

An adaptive 12-channel clip and 12 independent
mono clips can preserve the same underlying
recorded signals.

However, their editorial behavior differs.

The editor may want to:

- Adjust microphones independently.
- Select alternative source channels.
- Apply different effects.
- Use separate gain values.
- Edit individual microphones.
- Route microphones to different buses.

A converter that packages everything into an
adaptive component may retain the audio but
destroy the original editing workflow.

Conversely, splitting an intentionally adaptive
clip into independent mono tracks may also alter
the intended structure and processing behavior.

READER REQUIREMENT:

Determine both the underlying channel count and
the logical component format.

WRITER REQUIREMENT:

Reproduce the intended format and independently
editable components.

Never infer logical channel organization solely
from the physical recording's channel count.

Validate source and destination channel-capacity
limits against the actual target version.


============================================================
18. AUDIO ANGLE IDENTITY VS. AUDIO CHANNEL IDENTITY
============================================================

This distinction is mandatory for PremiereSolve.

Example:

    Audio angle:
        External production recorder.

    Physical audio channels:
        1 = Mix Left
        2 = Mix Right
        3 = Boom
        4 = Host Lav
        5 = Guest Lav

The external recorder is an audio source within
the multicam angle architecture.

The microphones are channels within that source.

The following relationship is valid:

    Audio angle = External recorder.
    Physical channel = Host Lav.

The following substitution changes its meaning:

    Audio angle = Host Lav.

The second representation turns a microphone
selection into an angle selection.

That can cause:

- Incorrect multicam angle counts.
- Incorrect camera switching behavior.
- Duplicate source structures.
- Incorrect metadata propagation.
- Incorrect audio inheritance.
- Loss of native source-channel selection.

PremiereSolve must maintain distinct identifiers:

    video_angle_id
    audio_angle_id
    logical_audio_component_id
    physical_audio_channel_id

These identifiers must not be collapsed into a
single generic "angle" field.

A native audio-only angle can be legitimate.

Creating artificial angles for every physical
channel merely to reproduce a menu is not
equivalent to preserving the original architecture.


============================================================
19. EDITORIAL AUDIO INSTANCE OVERRIDES
============================================================

USER-SIDE DYNAMIC:

An editor can use the same production recording
hundreds of times within a timeline.

Different instances may select different channels
from that recording.

Example:

    Clip 1 = Host Lav.
    Clip 2 = Boom.
    Clip 3 = Guest Lav.
    Clip 4 = Host Lav.

All four clips can reference the same underlying
media and multicam source.

BACKEND CHALLENGE:

The default source configuration and the effective
editorial instance selection are separate properties.

If the writer modifies the shared source clip to
represent Clip 2's microphone choice, every other
instance may inherit the wrong selection.

A source-level configuration cannot automatically
replace instance-level editorial behavior.

INTERMEDIATE REPRESENTATION:

    Source default:
        Logical component -> physical channel 4

    Editorial instance 1:
        Use inherited configuration.

    Editorial instance 2:
        Override physical channel to 3.

    Editorial instance 3:
        Override physical channel to 5.

    Editorial instance 4:
        Use inherited configuration.

The backend should retain whether a selection is:

- Inherited.
- Explicitly overridden.
- Derived from sequence output routing.
- Derived from multicam angle configuration.

WRITER REQUIREMENT:

Express each editorial instance's effective
selection using the appropriate destination
representation.

If the destination does not support the same
scope of override, construct a native alternative
without modifying unrelated instances.

Any required difference in editability must
be disclosed rather than silently ignored.


============================================================
20. LEFT/RIGHT CHANNELS AND MICROPHONE IDENTITIES
============================================================

A microphone identity and a physical audio channel
are not necessarily identical.

A recording may contain several named identities,
each with separately addressable left/right signals.

Example:

    Host L
    Host R

    Guest 1 L
    Guest 1 R

    Guest 2 L
    Guest 2 R

An editorial sequence may alternate between the
left and right recordings of the same named source.

Example:

    Segment 1:
        Host L

    Segment 2:
        Host R

    Segment 3:
        Host L

The converter must preserve these selections.

It must not deduplicate channels because they
share the same microphone name.

It must not automatically select the left side
because that is the first channel.

It must not automatically select whichever side
appears louder.

The editor's selected physical channel is the
authoritative editorial decision.

The backend should distinguish:

    Microphone label.
    Physical channel identity.
    Logical channel format.
    Selected source channel.
    Output speaker position.

Selecting the right channel of a recording does not
mean the resulting mono clip should be panned right.

Channel selection occurs at the input stage.

Panning occurs at the output routing stage.

The converter must preserve both independently.

The same principle applies to a production recorder
containing approximately 12 named identities and
24 independently selectable physical signals.

The actual recorded layout and source interpretation
must determine the mappings, not an assumed formula.


============================================================
21. SOURCE AUDIO METADATA AND MICROPHONE NAMES
============================================================

USER-SIDE DYNAMIC:

Professional production WAV files can contain
embedded recording metadata identifying microphones,
tracks and channel-related properties.

Resolve can display these names in its native
audio-channel selection interface when the source
and interpretation support them.

BACKEND CHALLENGE:

Several different names may exist for the same
underlying signal.

For example:

    File name:
        3A-002.wav

    Embedded track name:
        HOST

    Source clip display name:
        Gameplay Audio

    Multicam angle name:
        Production Sound

    Editorial track name:
        Dialogue A1

These are different metadata fields.

The converter must not use one as a substitute
for another.

Naming the editorial track HOST does not establish
the original embedded channel metadata.

Naming the multicam angle HOST does not establish
the underlying source-channel name.

READER REQUIREMENT:

Separate:

- Embedded recording metadata.
- Project-level source metadata.
- Logical audio channel labels.
- Multicam angle labels.
- Editorial track names.
- Editorial instance names.

WRITER REQUIREMENT:

Preserve the native source relationship that allows
the application to associate available channel
metadata with the actual recording.

Do not invent embedded metadata.

Do not copy microphone names into unrelated angle
or track fields as a substitute for native behavior.

The backend may read original WAV metadata when
the media is available.

However, it should not require original media
access merely to convert all project-defined
editorial relationships.

When the media is unavailable:

- Preserve known source references.
- Preserve known physical channel mappings.
- Preserve project-defined overrides.
- Mark unavailable intrinsic metadata as unknown.
- Allow the destination to perform normal relinking.

If native project serialization requires metadata
caching or explicit hydration, establish this
through controlled native fixture comparisons.

Do not assume relinking alone will repair a
malformed source audio architecture.


============================================================
22. WHY MEDIA RELINKING DOES NOT REPAIR AUDIO ROUTING
============================================================

USER-SIDE DYNAMIC:

An editor relinks an offline recording to its
original file.

The recording becomes available again.

BACKEND CHALLENGE:

Relinking and audio routing are separate operations.

Relinking establishes access to the physical media.

It does not necessarily establish:

- External audio synchronization.
- Correct source-channel interpretation.
- Multicam reference audio.
- Correct angle association.
- Editorial instance channel selection.
- Sequence output routing.
- Correct track format.
- Correct bus assignment.

Example:

    Media path = Correct.
    WAV file = Online.
    Physical channel count = Correct.
    Editorial source reference = Incorrect.

The clip may remain silent.

Another example:

    Media path = Correct.
    Physical channel count = Correct.
    Editorial source reference = Correct.
    Selected physical channel = Wrong.

The clip may play the wrong microphone.

Therefore:

Online media does not prove correct playback.

Correct playback does not prove correct source-channel
availability.

Correct channel names do not prove correct playback.

The backend must validate each relationship separately.


============================================================
23. MULTICAM AUDIO PROCESSING
============================================================

USER-SIDE DYNAMIC:

An editor can apply audio processing at multiple
levels within either application.

Examples:

- Clip gain.
- Audio volume keyframes.
- Panning.
- EQ.
- Compression.
- Limiting.
- Noise reduction.
- Track-level effects.
- Submix effects.
- Bus processing.

BACKEND CHALLENGE:

Processing can occur before or after a nested
multicam source exposes its audio.

Example:

Premiere:

    Physical microphone
        -> Internal source clip gain
        -> Internal source track compressor
        -> Sequence output
        -> Editorial clip gain
        -> Editorial track EQ
        -> Main output

A naive converter may apply all processing to the
destination editorial clip.

This can alter processing order and scope.

For example:

A compressor applied to a shared source sequence
track may affect every editorial use of that source.

A compressor applied to one editorial instance
affects only that instance.

These are different outcomes.

The backend must preserve:

    Processing scope.
    Processing order.
    Effect identity.
    Parameter values.
    Keyframes.
    Interpolation.
    Bypass state.
    Routing context.

The semantic model must be capable of representing
processing at several layers.

The destination writer should use native editable
equivalents where supported.

Approximate mappings should be identified.

Effects that require reanalysis, additional licenses
or unsupported plugins must be reported.

Do not silently discard internal processing while
claiming complete audio equivalence.


============================================================
24. AUDIO AVAILABILITY VS. AUDIO AUDIBILITY
============================================================

A source can be available without being audible.

Example:

Multicam source contains:

    12 production audio channels.
    6 camera scratch channels.

Editorial timeline uses:

    Host Lav.
    Guest Lav.

The other 16 channels may remain available for
future selection without being actively audible.

A converter must preserve both:

- The available source inventory.
- The current editorial signal selection.

Do not delete unused microphones simply because
the current edit does not use them.

Do not make every available microphone audible.

Do not enable every camera's scratch audio.

Do not assume that overlapping audio means all
signals should be mixed.

The backend should model:

    available
    selected
    enabled
    muted
    routed
    audible

These are different states.

Actual audibility may depend on several levels
of processing and routing.


============================================================
25. THE INTERMEDIATE REPRESENTATION
============================================================

PremiereSolve needs an intermediate representation
that preserves semantic relationships rather than
mirroring one application's native format.

The following is a proposed conceptual schema.

These names are not verified proprietary serialization
fields.

PROJECT:

    project_id
    source_application
    source_application_version
    bins
    media_assets
    source_clips
    synchronization_associations
    multicam_sources
    nested_sources
    editorial_timelines
    audio_routing_graphs
    processing_graphs

MEDIA ASSET:

    asset_id
    original_path
    original_file_name
    media_type
    source_time_reference
    duration
    frame_rate
    audio_sample_rate
    physical_audio_streams
    embedded_metadata
    media_availability
    metadata_provenance

SOURCE CLIP:

    source_clip_id
    referenced_asset_id
    project_display_name
    logical_audio_components
    interpretation
    metadata_overrides
    source_ranges
    synchronization_associations

PHYSICAL AUDIO CHANNEL:

    channel_id
    media_asset_id
    audio_stream_id
    physical_index
    embedded_name
    metadata_provenance

LOGICAL AUDIO COMPONENT:

    component_id
    source_clip_id
    audio_format
    channel_count
    logical_to_physical_mappings
    available_alternative_channels

AUDIO SYNC ASSOCIATION:

    association_id
    video_source_id
    audio_source_id
    temporal_mapping
    valid_source_ranges
    channel_mappings
    embedded_audio_policy
    scope

MULTICAM SOURCE:

    multicam_id
    name
    timebase
    source_time_origin
    duration
    angle_definitions
    audio_configuration
    reference_audio_relationship
    audio_routing_graph
    available_audio_components

MULTICAM ANGLE:

    angle_id
    parent_multicam_id
    angle_order
    angle_name
    angle_type
    source_instances
    source_time_mappings
    available_audio_relationships

AUDIO ROUTING NODE:

    node_id
    node_type
    owner_id
    inputs
    outputs
    channel_format
    processing_chain
    enabled_state

AUDIO ROUTING EDGE:

    edge_id
    source_node
    source_channel
    destination_node
    destination_channel
    gain
    pan
    routing_conditions
    temporal_mapping

EDITORIAL TIMELINE:

    timeline_id
    display_name
    timebase
    timeline_start_timecode
    track_definitions
    video_instances
    audio_instances
    routing_graph
    processing_graph

EDITORIAL AUDIO INSTANCE:

    instance_id
    parent_timeline_id
    referenced_source_id
    source_type
    timeline_start
    timeline_duration
    source_in
    source_out
    time_mapping
    selected_audio_angle
    selected_audio_component
    selected_sequence_output
    selected_physical_channels
    mapping_override
    gain
    pan
    effects
    keyframes
    enabled_state
    linked_instance_ids

EDITORIAL VIDEO INSTANCE:

    instance_id
    parent_timeline_id
    referenced_source_id
    source_type
    timeline_start
    timeline_duration
    source_in
    source_out
    selected_video_angle
    time_mapping
    effects
    keyframes
    linked_instance_ids

The actual implementation may use different classes,
objects or storage structures.

The critical requirement is that these relationships
remain independently representable.


============================================================
26. AUDIO ROUTING AS A DIRECTED GRAPH
============================================================

The backend should represent audio routing as
connections between signal-producing and
signal-consuming objects.

Possible node types:

    Physical source channel.
    Logical clip component.
    Synchronized source.
    Multicam audio angle.
    Reference audio source.
    Sequence audio track.
    Sequence output.
    Editorial clip.
    Editorial audio track.
    Submix.
    Bus.
    Processing stage.

A direct audio instance might resolve as:

    Physical WAV channel 7
        -> Logical mono source
        -> Editorial audio clip
        -> Editorial track
        -> Main bus

A Premiere multicam instance might resolve as:

    Physical WAV channel 7
        -> Logical mono source
        -> Source sequence audio track A3
        -> Sequence output 4
        -> Editorial nested audio clip
        -> Editorial track
        -> Main bus

A Resolve multicam instance might resolve as:

    Physical WAV channel 7
        -> Synchronized source configuration
        -> Multicam reference audio
        -> Editorial source-channel selection
        -> Editorial track
        -> Main bus

The graph allows the backend to recognize that
these structurally different paths can retrieve
the same recorded audio.

However, the paths are only functionally equivalent
if timing, selection, processing and routing are
also preserved.

The routing graph should retain symbolic references
to original sources.

It does not need to decode every audio sample during
ordinary project conversion.

Audio analysis becomes useful during optional
validation or when media-dependent interpretation
cannot otherwise be established.


============================================================
27. SIGNAL PROVENANCE
============================================================

Every effective editorial audio signal should have
traceable provenance.

For a simple source-channel selection, a diagnostic
representation could contain:

    Editorial instance:
        1047

    Timeline:
        MTG_V1

    Multicam:
        Gameplay Scene 2

    Source file:
        3A-002.wav

    Physical channel:
        9

    Embedded channel label:
        Known from original media, if available

    Source time:
        00:12:35.250

    Logical format:
        Mono

    Selected audio angle:
        Production sound

    Source processing:
        None

    Editorial processing:
        Gain adjustment

    Destination track:
        A4

This provides an interpretable explanation of
which signal the source project is using.

For a composite signal, provenance may contain
multiple contributing sources.

For example:

    Source output 3:

        Contributor A:
            WAV physical channel 4.
            Gain adjustment.
            Valid time range.

        Contributor B:
            WAV physical channel 7.
            Compressor.
            Valid time range.

        Shared processing:
            Submix EQ.

The backend must not reduce this composite
to whichever contributing channel appears first.

Signal provenance should support:

- One-to-one routes.
- One-to-many routes.
- Many-to-one routes.
- Time-varying routes.
- Angle-dependent routes.
- Instance-dependent routes.
- Nested source relationships.


============================================================
28. PREMIERE READER RESPONSIBILITIES
============================================================

The Premiere Reader must perform more than
timeline extraction.

Its audio responsibilities include:

1. Identify all media assets.

2. Identify project-level source clip objects.

3. Resolve logical audio channel configurations.

4. Distinguish physical media channels from
   logical source components.

5. Identify merged clips.

6. Identify ordinary nested sequences.

7. Identify native multicam source sequences.

8. Resolve internal video and audio placements.

9. Resolve source sequence time origins.

10. Resolve multicam angle relationships.

11. Resolve audio track formats.

12. Resolve sequence audio output configuration.

13. Resolve track routing and output assignments.

14. Identify audio processing scope.

15. Resolve editorial nested audio references.

16. Determine selected audio components.

17. Resolve physical source provenance.

18. Preserve per-instance channel overrides.

19. Preserve audio/video linkage.

20. Preserve source and editorial metadata separately.

21. Identify which source signals are available
    but not currently selected.

22. Identify unsupported or unresolved structures.

The Premiere Reader should not assume that:

- Every sequence named Multicam is a multicam.
- Every audio track represents a physical channel.
- Every nested audio output is a direct microphone.
- Every source sequence has a stereo output.
- Every multicam uses the same audio mode.
- Every editorial clip inherits the same channel.
- Every source recording is currently accessible.

The reader should produce a sufficiently complete
representation for the destination planner to
make informed decisions.


============================================================
29. RESOLVE READER RESPONSIBILITIES
============================================================

The Resolve Reader must understand the project's
Media Pool, synchronization and multicam relationships.

Its audio responsibilities include:

1. Identify physical media assets.

2. Identify Media Pool source objects.

3. Resolve source audio configuration.

4. Resolve externally synchronized audio.

5. Determine whether embedded camera audio
   is retained or replaced.

6. Resolve source-channel mappings.

7. Identify native multicam objects.

8. Identify ordinary timelines and compound clips.

9. Determine multicam audio configuration.

10. Resolve reference audio relationships.

11. Resolve audio-only angles.

12. Resolve individual angle source coverage.

13. Resolve source audio availability.

14. Resolve editorial video angle selections.

15. Resolve editorial audio angle selections.

16. Resolve editorial source-channel selections.

17. Preserve independent mono and stereo behavior.

18. Resolve timeline audio track formats.

19. Resolve Fairlight routing and processing.

20. Preserve source and editorial metadata separately.

21. Identify source-channel availability beyond
    the current editorial selection.

22. Identify unsupported or unresolved structures.

The Resolve Reader should not assume that:

- Active audio comes from the selected video angle.
- An external WAV is physically embedded in
  the synchronized camera file.
- Every multicam uses adaptive audio.
- Every multicam uses native source channels.
- Every multicam uses fixed reference audio.
- Every source audio relationship belongs to
  a multicam.
- Every channel label identifies a physical
  source channel without additional mapping.


============================================================
30. THE DESTINATION REPRESENTATION PLANNER
============================================================

The destination planner should determine how
the normalized project can be expressed in the
target application's native architecture.

This is necessary because several source structures
may have more than one legitimate destination
representation.

For Premiere to Resolve, possible candidates include:

- Source Audio Channels multicam.
- Reference Audio multicam.
- Adaptive Tracks multicam.
- All Angles multicam, where supported.
- Native synchronized Media Pool sources.
- Independent audio-only multicam angles.
- Direct audio timeline placements.
- Additional native routing structures.

For Resolve to Premiere, possible candidates include:

- Fixed production audio multicam.
- Camera-dependent switched audio multicam.
- Independently routed sequence outputs.
- Adaptive source sequence outputs.
- Native merged source representations, where suitable.
- Direct audio placements.
- Additional native sequence routing.

The planner should evaluate each candidate based on:

1. Correct playback.
2. Correct synchronization.
3. Preserved physical channel selections.
4. Preserved source availability.
5. Preserved angle behavior.
6. Preserved processing.
7. Preserved editability.
8. Compatibility with the target version.
9. Valid native serialization.

Do not select a representation simply because it
was successful for a previous test project.

Do not globally force every input project into
one audio configuration.

The planner should select the simplest native
representation that preserves the actual source
behavior and required editorial capabilities.

If no exact equivalent exists, retain the original
semantic information and report the limitation.


============================================================
31. RESOLVE WRITER CONSTRUCTION ORDER
============================================================

The Resolve Writer must construct dependent
relationships in a logically valid order.

Recommended construction stages:

STAGE 1: MEDIA IDENTITY

Establish all physical media references and
project-level source identities.

STAGE 2: SOURCE CONFIGURATION

Construct the source's logical audio interpretation
and physical channel mappings.

STAGE 3: SYNCHRONIZATION

Construct source-level external audio associations
where required.

Preserve resolved offsets and source coverage.

STAGE 4: MULTICAM SOURCE CONTENT

Construct the angle definitions, source placements
and source-time relationships.

STAGE 5: MULTICAM AUDIO CONFIGURATION

Construct the appropriate native audio mode.

Establish reference audio or angle audio
relationships where applicable.

STAGE 6: EXPOSE AUDIO COMPONENTS

Ensure the multicam presents the required logical
audio components and available source channels.

STAGE 7: EDITORIAL TIMELINES

Construct editorial video and audio instances
using the completed native source relationships.

STAGE 8: INSTANCE SELECTIONS

Apply the original camera angles, audio angles,
audio channel selections and instance overrides.

STAGE 9: ROUTING AND PROCESSING

Apply supported track formats, buses, gain,
panning, effects and automation.

STAGE 10: NATIVE PROJECT SERIALIZATION

Serialize the complete object graph using
verified destination format structures.

STAGE 11: VALIDATION

Validate reference integrity, timeline structure,
source availability and supported native behavior.

This is a conceptual dependency order.

It is not an assertion that Resolve's proprietary
file format must physically serialize objects in
exactly this sequence.

A native writer may need to allocate identifiers
first and resolve references in subsequent passes.

The important principle is that every referenced
object and relationship exists and is internally
consistent in the completed project.


============================================================
32. PREMIERE WRITER CONSTRUCTION ORDER
============================================================

The Premiere Writer should perform the inverse
semantic reconstruction.

STAGE 1: MEDIA IDENTITY

Construct original media references.

STAGE 2: SOURCE CLIP INTERPRETATION

Construct the appropriate logical source clips
and physical channel mappings.

STAGE 3: SOURCE ASSOCIATION TRANSLATION

Translate Resolve source audio associations into
appropriate Premiere source structures or
synchronized sequence placements.

STAGE 4: SOURCE SEQUENCES

Construct the internal camera and audio layouts
required for native multicam source sequences.

STAGE 5: MULTICAM CONFIGURATION

Establish native multicam identity and angle
organization.

STAGE 6: AUDIO TRACK CONFIGURATION

Construct required mono, stereo, adaptive or
multichannel track formats.

STAGE 7: SEQUENCE OUTPUT ROUTING

Configure how the internal source audio signals
reach the source sequence's exposed outputs.

STAGE 8: EDITORIAL SEQUENCES

Construct parent sequence instances referencing
the completed multicam sources.

STAGE 9: EDITORIAL SELECTIONS

Preserve camera selections, audio selections,
source ranges and instance-specific behavior.

STAGE 10: AUDIO PROCESSING

Translate supported clip, track and output
processing.

STAGE 11: NATIVE SERIALIZATION

Write a complete and internally consistent
PRPROJ project.

STAGE 12: VALIDATION

Ensure the output opens and that native multicam
and audio functionality are retained.

Again, this is a dependency model rather than
a claim about Premiere's proprietary serialized
object ordering.


============================================================
33. WHY PREMIERE TO RESOLVE HAS BEEN MORE DIFFICULT
============================================================

This section describes a likely explanation for
PremiereSolve's historical conversion difficulty.

It is not a claim that one direction is inherently
more difficult for every possible project.

A synchronized Premiere source sequence can
contain the complete visible arrangement of
cameras and production audio.

However, Premiere may expose that audio through
its internal sequence routing.

Resolve may require a different native source
relationship to expose equivalent underlying
microphone channels through the intended multicam
workflow.

A Premiere to Resolve writer must therefore:

- Read the nested sequence.
- Resolve its audio track routing.
- Identify the contributing physical sources.
- Reconstruct source-time mappings.
- Determine whether source-level audio sync
  is required.
- Construct the native multicam.
- Configure its audio exposure mode.
- Establish source-channel availability.
- Reconstruct editorial selections.

The visible timeline is only one portion of
the required output.

A reverse conversion may, in certain workflows,
allow Resolve's source associations to be
represented through synchronized audio placements
and explicit Premiere sequence outputs.

That can be a more direct representation of the
relevant signals.

However, Resolve to Premiere becomes equally
complex when the original project contains:

- Multiple external audio associations.
- Instance-level source-channel overrides.
- Complex Fairlight processing.
- Multiple reference and angle audio structures.
- Time-dependent routing.
- Wide adaptive audio components.
- Metadata-dependent native channel behavior.

The architecture should therefore support both
directions as independent native implementations.

Success in one direction does not prove that
reversing the same object mapping will work.


============================================================
34. CONCRETE END-TO-END EXAMPLE
============================================================

INPUT:

Premiere project containing a multicam named
Gameplay Scene 2.

Video:

    11 camera angles.

Production sound:

    3A-002.wav.

Physical channel layout:

    24 channels.

The following channel assignments are hypothetical
examples for illustrating the backend.

Premiere internal routing:

    WAV physical channel 7
        -> Logical mono component 3
        -> Source sequence track A4
        -> Sequence output 2

    WAV physical channel 8
        -> Logical mono component 4
        -> Source sequence track A5
        -> Sequence output 3

Editorial sequence:

    Instance A:
        Video angle 6.
        Audio output 2.

    Instance B:
        Video angle 9.
        Audio output 3.

    Instance C:
        Video angle 2.
        Audio output 2.

The Premiere Reader must resolve:

    Instance A:
        Physical WAV channel 7.

    Instance B:
        Physical WAV channel 8.

    Instance C:
        Physical WAV channel 7.

The Resolve planner determines whether a native
Reference Audio multicam or Source Audio Channels
configuration preserves the source behavior.

Assume Reference Audio is appropriate for
this example.

The Resolve Writer creates:

    Original physical media:
        3A-002.wav.

    Native multicam:
        Gameplay Scene 2.

    Video angles:
        All 11 original cameras.

    Reference audio source:
        3A-002.wav.

    Available source channels:
        All required original channels.

    Editorial instance A:
        Video angle 6.
        Physical source channel 7.

    Editorial instance B:
        Video angle 9.
        Physical source channel 8.

    Editorial instance C:
        Video angle 2.
        Physical source channel 7.

The converted project must retain:

- Original camera count.
- Original camera ordering.
- Original video coverage.
- Original audio synchronization.
- Original editorial positions.
- Original microphone selections.
- Alternative microphone availability.
- Original physical media identity.
- Native multicam editability.

What the converter must NOT do:

    Map Premiere output 2 to WAV channel 2.

    Map Premiere output 3 to WAV channel 3.

    Create 24 microphone-specific video angles.

    Create 24 artificial physical WAV files.

    Replace all audio with a stereo mix.

    Globally modify the source clip for each
    editorial instance.

    Duplicate the production recording across all
    camera angles without a source-driven reason.

    Preserve only the selected cameras and discard
    the remaining native multicam coverage.

The conversion should preserve the editor's decisions,
not the superficial numbering of the source project.


============================================================
35. RELATIONSHIP TO PREVIOUS PREMIERESOLVE TESTING
============================================================

Historical conversion feedback should be treated
as regression evidence.

It should not be treated as a complete specification
of native project serialization.

V7 AND V8:

Earlier Resolve to Premiere development established
working multicam-related conversion behavior.

The reported successful V8 tests included native
multicam functionality, source synchronization,
correct editorial placements and mixed ordinary
media/multicam usage.

These validated behaviors should remain regression
targets for the Premiere Writer.

Do not sacrifice working Resolve to Premiere
functionality while developing the reverse direction.

V25A:

The user confirmed working editorial audio playback
during Premiere to Resolve development.

This indicates that the generated project achieved
a usable signal path for the tested material.

The relevant writer implementation, if available,
should be examined to determine which native
relationships enabled that playback.

Successful playback does not independently prove
that every available channel, metadata property
or audio selection scope was preserved.

V25B:

The user reported that microphone names were being
placed in the audio angle selection interface rather
than the actual source audio channel interface.

This is an important semantic distinction.

It demonstrates that a correctly named menu can
still represent the wrong native operation.

The backend should preserve audio angle identity
and source-channel identity independently.

V27:

The user confirmed correct editorial routing and
selectable audio channels.

However, the channel labels remained generic.

Direct native import of the original 3A-002 media
exposed actual microphone names.

This suggests that:

- The original media contained usable channel
  metadata.
- The converted project had achieved at least
  some functional audio routing and selection.
- Native channel metadata exposure remained an
  unresolved relationship.

Possible explanations include:

- Incomplete source metadata propagation.
- Different source interpretation.
- Synthetic intermediate audio components.
- Incomplete source identity references.
- A different multicam audio mode.
- Native metadata hydration behavior.

The exact cause cannot be established solely from
the reported symptoms.

Compare the actual V27 project and writer with
a natively constructed Resolve multicam using
the same source media and channel configuration.

If the original working writer implementations
are available, inspect and preserve them as
regression references.

Do not reconstruct or invent historical writer
code based only on the version numbers.


============================================================
36. DIAGNOSTIC CLASSIFICATION OF AUDIO FAILURES
============================================================

PremiereSolve should distinguish failure categories.

CATEGORY A: SOURCE RESOLUTION FAILURE

Symptoms:

    Media is offline.
    Recording cannot be located.
    Incorrect source file is linked.

Investigate:

    Media identity.
    File references.
    Relinking information.
    Source object references.

CATEGORY B: SYNCHRONIZATION FAILURE

Symptoms:

    Correct audio plays at the wrong time.
    Audio drifts relative to video.
    Audio begins or ends incorrectly.

Investigate:

    Source origins.
    Temporal mappings.
    Sync offsets.
    Timebases.
    Source coverage.
    Source trims.
    Retiming.

CATEGORY C: CHANNEL MAPPING FAILURE

Symptoms:

    The wrong microphone plays.
    Left/right selection is incorrect.
    Multiple intended channels retrieve the same signal.

Investigate:

    Physical channel mapping.
    Logical components.
    Sequence output assignments.
    Instance overrides.
    Index conventions.

CATEGORY D: MULTICAM EXPOSURE FAILURE

Symptoms:

    Multicam exists.
    Internal audio exists.
    Editorial audio is absent or inaccessible.

Investigate:

    Multicam audio mode.
    Native object type.
    Reference audio relationships.
    Audio angle availability.
    Exposed audio components.
    Editorial source references.

CATEGORY E: METADATA EXPOSURE FAILURE

Symptoms:

    Audio plays correctly.
    Channel selections work.
    Microphone labels are generic or missing.

Investigate:

    Embedded metadata availability.
    Native source identity.
    Logical channel configuration.
    Metadata propagation.
    Relinking and hydration behavior.

CATEGORY F: INSTANCE SCOPE FAILURE

Symptoms:

    Changing one clip's microphone changes
    several unrelated clips.

Investigate:

    Shared source configuration.
    Instance-level overrides.
    Source versus editorial object identity.
    Inherited settings.

CATEGORY G: ROUTING FAILURE

Symptoms:

    Correct source and channel are selected,
    but the resulting audio remains silent
    or reaches the wrong destination.

Investigate:

    Track enable states.
    Clip enable states.
    Muting.
    Output assignments.
    Submix routing.
    Bus routing.
    Channel formats.
    Gain and panning.

CATEGORY H: NATIVE SERIALIZATION FAILURE

Symptoms:

    Project is damaged.
    Project will not open.
    Multicam references are rejected.
    Application crashes while loading the project.

Investigate:

    Native object completeness.
    Required identifiers.
    Reference integrity.
    Object types.
    Serialization compatibility.
    Version-specific structures.

A serialization failure must not automatically be
treated as an audio routing failure.

Resolve source identity and structural validity
before diagnosing higher-level editorial behavior.


============================================================
37. NATIVE PROJECT FORMAT LIMITATIONS
============================================================

PremiereSolve's intended output is native project
files:

    PRPROJ
    DRP
    DRT

The official application documentation establishes
the expected user-facing functionality.

It does not necessarily document all proprietary
internal object structures needed to generate
native project files.

Consequently, there are two independent engineering
tasks.

TASK A:

Determine the correct semantic representation.

Example:

    A Resolve multicam should expose the underlying
    production audio's physical channels.

TASK B:

Determine the actual native serialization required
to implement that representation.

Example:

    Which native project objects and references
    produce that behavior when Resolve opens
    the generated project?

Understanding Task A does not automatically
solve Task B.

A conceptually correct intermediate representation
can still produce a damaged project if the native
writer creates invalid or incomplete objects.

Native writer development should be grounded in:

- Known valid native projects.
- Controlled project differences.
- Verified native object relationships.
- Reference integrity.
- Application-version compatibility.
- Repeatable application-level testing.

Do not invent native field names based on conceptual
schema names from this document.

Do not assume undocumented APIs can construct
every required native structure.

Do not assume XML export contains sufficient
information to reconstruct every native multicam
and audio relationship.


============================================================
38. CONTROLLED NATIVE DIFFERENTIAL TESTING
============================================================

The most useful native format investigation is
a controlled comparison between projects created
by the actual editing applications.

Example:

Native Resolve Project A:

    One multicam.
    One production WAV.
    Editorial mono audio selects channel 3.

Native Resolve Project B:

    Identical project.
    Editorial mono audio selects channel 4.

Only one editor-facing property changes.

Compare the native serialized representations.

Determine:

    Which object changed?
    Which reference changed?
    Which mapping changed?
    Was the change instance-level?
    Did any shared source object change?
    Was additional metadata regenerated?

Additional controlled comparisons:

1. Camera audio before and after external sync.

2. Replace camera audio versus retain camera audio.

3. Ordinary timeline versus native multicam.

4. Adaptive Tracks versus Source Audio Channels.

5. Source Audio Channels versus Reference Audio.

6. Reference Audio versus All Angles.

7. Audio angle 1 versus audio angle 2.

8. Physical channel 1 versus physical channel 2.

9. Mono versus stereo interpretation.

10. Left source channel versus right source channel.

11. Fixed audio versus audio switching.

12. Source-level mapping versus instance override.

13. Original source import versus converted import.

14. Generic channel labels versus native labels.

15. Media offline versus media relinked.

16. Independent production audio versus source-linked
    production audio.

17. One sequence audio output versus multiple outputs.

18. Direct source audio versus a processed sequence output.

19. A source with nonzero synchronization offset.

20. A source containing multiple discontinuous recordings.

The purpose is not simply to identify differing
bytes or fields.

The purpose is to establish the native relationship
responsible for the observed behavior.

The resulting verified relationships should inform
the actual reader and writer implementations.


============================================================
39. VALIDATION USING AUDIO SIGNAL IDENTITY
============================================================

Visual inspection alone is insufficient.

A converted timeline may appear correct while
playing the wrong channel.

PremiereSolve development should use synthetic
multichannel test recordings in addition to
real production projects.

Example:

Create a 24-channel WAV in which every physical
channel contains a distinguishable test signal.

Possible channel identifiers:

    Unique spoken channel numbers.
    Distinct test tones.
    Distinct transient patterns.
    Embedded track labels.

All channels remain within one physical WAV.

Create editorial instances using known physical
channel selections.

Convert the project.

Validate the resulting rendered or monitored
signals against the expected selections.

This identifies:

- Off-by-one channel errors.
- Incorrect stereo pairing.
- Incorrect source interpretation.
- Incorrect output routing.
- Accidental mono summing.
- Duplicate channel mappings.
- Incorrect instance overrides.
- Missing source coverage.
- Timing errors.
- Unintended cross-channel playback.

Use longer continuous recordings to validate
timing across the full source range.

A project that plays correctly for the first
30 seconds may still contain incorrect coverage
or offsets later in the multicam.

Use source reference integrity checks in addition
to audio validation.

These tests belong to the development and regression
suite.

They should not require every commercial conversion
to render or analyze all of the user's media.


============================================================
40. VALIDATION OF NATIVE EDITABILITY
============================================================

Playback is necessary but insufficient.

A converted project should also retain the user's
ability to modify it.

Validate that the destination user can:

- Switch to unused camera angles.
- Select alternative microphones.
- Access available source-channel names.
- Change an individual editorial audio instance.
- Adjust synchronization where appropriate.
- Trim clips into available source handles.
- Open native multicam source contents.
- Change supported audio routing.
- Inspect original media.
- Apply native audio effects.
- Relink original files.
- Save and reopen the project.

An output that sounds correct but lacks these
capabilities may be a useful flattened interchange
result.

It is not necessarily a successful native
PremiereSolve conversion.

Native editability must be treated as a separate
acceptance dimension.


============================================================
41. VERSION-AWARE CONVERSION
============================================================

The backend must account for changes in application
behavior across versions.

Resolve 19.1:

    Introduced native source-channel access
    for multicams and improved mono channel
    selection from editorial instances.

Resolve 20:

    Introduced fixed reference audio
    configuration for multicams.

Resolve 21:

    Introduced the All Angles multicam
    audio configuration.

The planner must know which functionality
exists in the target version.

A project generated for Resolve 20 should not
depend on a Resolve 21-only audio mode.

A Resolve 21 project should not be forced into
an older adaptive representation if a more
accurate native configuration is available.

Maintain separate concepts for:

    Source application version.
    Source project format version.
    Destination application version.
    Destination project format version.
    Supported destination capabilities.

When a required native behavior is unavailable
in the target version, determine whether another
native representation can preserve it.

Otherwise report the limitation explicitly.


============================================================
42. PROJECT PACKAGING AND SOURCE DEPENDENCIES
============================================================

PremiereSolve must preserve the distinction between
a complete project and an individual timeline.

PRPROJ:

    Complete Premiere project containing sequences,
    source clips, bins and associated dependencies.

DRP:

    Complete Resolve project.

DRT:

    Individual Resolve timeline interchange with
    the relevant native timeline representation.

For Premiere to Resolve:

    Generate the full DRP.

    Generate individual DRTs for intended
    editorial sequences.

For Resolve to Premiere:

    Generate the complete PRPROJ from a DRP.

    Generate individual self-contained Premiere
    project outputs when required by the selected
    packaging behavior.

For DRT to Premiere:

    Generate a PRPROJ containing the corresponding
    editorial sequence and required dependencies.

Audio relationships must survive project extraction.

An isolated editorial timeline referencing a multicam
must retain the multicam's required source objects
and audio dependencies in the destination representation.

A self-contained project file does not mean that
all physical media is embedded inside it.

It means the required project-level structures and
references are present for normal media relinking.

The writer must preserve dependencies when
extracting individual timelines.

It must not accidentally remove a synchronized
audio source because that recording is not directly
visible on the exported editorial timeline.

All intended editorial timelines must remain
accessible, including timelines outside a
particular bin or folder named CUTS.


============================================================
43. ARCHITECTURAL FAILURE MODES TO AVOID
============================================================

Do not treat XML as the authoritative representation
of every native project relationship.

Do not treat a multicam as an ordinary stack.

Do not treat a compound clip as a native multicam.

Do not assume track numbers identify microphones.

Do not assume sequence outputs identify physical
source channels.

Do not assume video angle selection determines
the active audio source.

Do not assume matching microphone names prove
matching source signals.

Do not create artificial angles for every audio
channel.

Do not create synthetic physical media files
as a default channel-mapping strategy.

Do not globally apply editorial instance overrides.

Do not replace all audio with a stereo mix.

Do not automatically perform waveform sync when
the original project already contains valid sync.

Do not discard alternative microphones simply
because they are currently unused.

Do not reconstruct every multicam using the
same audio mode.

Do not require every synchronized audio source
to belong to a multicam.

Do not assume all source audio is synchronized
at the Media Pool level.

Do not sacrifice native metadata ingestion to
make the converted project look correct.

Do not silently flatten unsupported native structures.

Do not assume successful project opening proves
correct audio conversion.

Do not assume successful audio playback proves
complete native functionality.

Do not hardcode behavior around one production
project's file names, track numbers, sequence
names or microphone count.


============================================================
44. IMPLEMENTATION PRIORITIES
============================================================

The following is a recommended dependency-based
development order, not a restriction on how the
software must be internally organized.

FOUNDATION:

Establish reliable native project readers and
writers in both directions.

Preserve complete object identity, references,
timebases and dependencies.

SOURCE AUDIO:

Establish accurate physical media identity and
logical channel interpretation.

SYNCHRONIZATION:

Preserve reusable source audio associations and
container-specific timing relationships.

MULTICAM:

Preserve native multicam objects, full source
coverage and angle configurations.

ROUTING:

Resolve the actual source of every active
editorial audio signal.

EDITORIAL AUDIO:

Preserve instance-level physical channel
selection, mono/stereo interpretation and
independent audio/video selections.

SOURCE AVAILABILITY:

Preserve all required alternative microphones
and native channel-switching functionality.

METADATA:

Preserve native source-channel labels and
project-defined metadata independently.

PROCESSING:

Preserve supported audio processing, routing,
keyframes, panning and automation.

PACKAGING:

Generate complete projects and independent
editorial timeline outputs with their
required dependencies.

REGRESSION:

Maintain successful test cases in both
conversion directions.

These capabilities should be developed as
compatible parts of the same architecture.

Avoid rebuilding the entire reader or writer
around whichever narrow symptom appeared in
the most recent test.


============================================================
45. FINAL ACCEPTANCE STANDARD
============================================================

PremiereSolve should translate the original
editorial project into a functionally equivalent
native project.

For each applicable editorial audio instance,
the destination must preserve:

- The original physical source signal.
- The original source time.
- The original editorial placement.
- The original synchronization relationship.
- The intended channel format.
- The original physical channel selection.
- The intended camera selection.
- The intended audio source selection.
- Independent microphone access.
- The available alternative sources.
- The intended audio routing.
- The supported processing.
- The original scope of editorial overrides.

The user should be able to open the converted project
and continue working without manually reconstructing
the multicams or production audio.

The distinction is:

    A timeline converter transfers clip placements.

    A native project converter transfers the
    relationships that make those placements
    functional and editable.

PremiereSolve is intended to be the latter.

The reader must understand what the original
application is doing.

The semantic layer must preserve what those
decisions mean.

The planner must identify the native destination
equivalent.

The writer must recreate that behavior using valid
destination objects and relationships.

Validation must confirm both playback and editability.


============================================================
46. PRIMARY DOCUMENTATION
============================================================

ADOBE PREMIERE PRO

Multi-camera source sequence creation:

https://helpx.adobe.com/premiere/desktop/edit-projects/set-up-multi-camera-sequences-for-editing/create-a-multi-camera-source-sequence.html

Multi-camera target sequences:

https://helpx.adobe.com/premiere/desktop/edit-projects/set-up-multi-camera-sequences-for-editing/create-and-edit-a-multi-camera-target-sequence.html

Source audio channel mapping:

https://helpx.adobe.com/premiere/desktop/add-audio-effects/advanced-audio-techniques/change-source-audio-channel-mapping.html

Audio channel mapping:

https://helpx.adobe.com/in/premiere/desktop/add-audio-effects/advanced-audio-techniques/audio-channel-mapping.html

Track output channel assignments:

https://helpx.adobe.com/ca/premiere/desktop/add-audio-effects/apply-audio-effects/pan-or-balance-an-adaptive-track.html

Multiple audio output assignments:

https://helpx.adobe.com/premiere/desktop/add-audio-effects/advanced-audio-techniques/assign-multiple-audio-channels.html


BLACKMAGIC DESIGN DAVINCI RESOLVE

Resolve Media and audio synchronization:

https://www.blackmagicdesign.com/products/davinciresolve/media/

Resolve 19.1 New Features Guide:

https://documents.blackmagicdesign.com/SupportNotes/DaVinci_Resolve_19_1_New_Features_Guide.pdf

Relevant pages:
    16-17, native multicam source channels
    and editorial mono channel selection.

Resolve 20 New Features Guide:

https://documents.blackmagicdesign.com/SupportNotes/DaVinci_Resolve_20_New_Features_Guide.pdf

Relevant page:
    56, fixed reference audio for multicams.

Resolve 21 New Features Guide:

https://documents.blackmagicdesign.com/SupportNotes/DaVinci_Resolve_21_New_Features_Guide.pdf

Relevant page:
    72, All Angles audio and source clip extents.

Resolve training:

https://www.blackmagicdesign.com/products/davinciresolve/training

Resolve support and reference documentation:

https://www.blackmagicdesign.com/support


PRODUCTION AUDIO METADATA

Broadcast Wave Format:

https://tech.ebu.ch/publications/tech3285

iXML production audio metadata:

https://www.ixml.info/


============================================================
47. SCOPE OF THIS ENGINEERING DOCUMENT
============================================================

This document establishes:

- The intended functional relationships.
- The required semantic distinctions.
- The backend translation challenges.
- Recommended reader and writer responsibilities.
- Proposed intermediate data structures.
- Native representation planning.
- Validation requirements.
- Historical regression targets.

It does not establish undocumented proprietary
PRPROJ, DRP or DRT field names.

It does not contain recovered V7, V8, V25A or V27
writer source code.

It does not prove the root cause of historical
conversion failures without inspecting the
corresponding native files and implementations.

Use this document as architectural guidance for
building and evaluating PremiereSolve.

Determine actual native serialization through
verified project inspection and application-level
testing.

Do not allow speculative implementation details
to override documented behavior or successful
native project evidence.