PREMIERE PRO VS. DAVINCI RESOLVE
MULTICAM AUDIO ARCHITECTURE, SYNCHRONIZATION,
CHANNEL ROUTING, AND BIDIRECTIONAL TRANSLATION

PURPOSE

Understand how Adobe Premiere Pro and DaVinci Resolve
handle synchronized production audio, native multicam
containers, external audio recordings, audio channel
mapping, editorial audio selections, and the relationships
between these components.

This document is intended to inform the development of
a native bidirectional project conversion application.

Target formats:
- Adobe Premiere Pro PRPROJ
- DaVinci Resolve DRP
- DaVinci Resolve DRT

Primary target versions:
- Premiere Pro 26
- DaVinci Resolve 20
- DaVinci Resolve 21

The following describes documented application behavior
and proposed translation architecture. It does not claim
to establish undocumented proprietary serialization fields.


==================================================
1. FUNDAMENTAL ARCHITECTURAL DIFFERENCE
==================================================

Premiere Pro and DaVinci Resolve can accomplish many
of the same editorial tasks, but their common approaches
to multicam audio differ substantially.

Premiere's traditional multicam workflow is primarily
sequence-oriented.

Resolve offers a source-oriented audio synchronization
workflow in addition to multicam-level and timeline-level
synchronization.

These are architectural tendencies, not absolute
limitations. Both applications support several different
ways of organizing synchronized audio.

PREMIERE:

Original media
    -> Source clip interpretation
    -> Audio channel mapping
    -> Multicam source sequence
    -> Internal audio track routing
    -> Sequence output channels
    -> Editorial sequence instances
    -> Editorial audio processing
    -> Sequence mix output

DAVINCI RESOLVE:

Original media
    -> Media Pool source clip
    -> Source audio interpretation
    -> Optional external audio synchronization
    -> Native multicam container
    -> Multicam audio configuration
    -> Audio angle and source-channel selection
    -> Editorial timeline instances
    -> Fairlight track and bus processing
    -> Timeline mix output

Premiere commonly establishes the relationship between
video and separately recorded audio by placing those
assets within a synchronized source sequence.

Resolve can establish that relationship before multicam
creation by associating external audio with individual
Media Pool video clips.

Resolve can also synchronize an independent audio-only
angle within the multicam itself.

The distinction is important because identical-looking
internal timelines do not necessarily provide identical
audio behavior when nested into an editorial timeline.


==================================================
2. THE FIVE DISTINCT AUDIO RELATIONSHIPS
==================================================

A converter must distinguish at least five independent
relationships.

1. Source media identity.
2. Source audio channel interpretation.
3. Audio/video synchronization.
4. Multicam angle organization and audio routing.
5. Editorial timeline instance selection and processing.

These relationships must not be treated as interchangeable.

For example:

A WAV file being present in the media pool does not
mean it is synchronized to a camera.

A WAV file being synchronized to a camera does not
mean its channels are exposed through the multicam.

A WAV file appearing inside a multicam does not mean
the multicam's editorial audio component references it.

A visible audio clip does not guarantee that a valid
physical source channel is being read.

An audio channel having a microphone's name does not
guarantee that it plays that microphone.

A camera angle selection is not an audio channel
selection.

Audio playback is the result of correctly resolving
all applicable relationships.


==================================================
3. SOURCE MEDIA AND PHYSICAL AUDIO CHANNELS
==================================================

Consider a production recording named:

SCENE_01_AUDIO.wav

The file contains 12 physical audio channels:

Channel 1: Mix Left
Channel 2: Mix Right
Channel 3: Boom
Channel 4: Host Lav
Channel 5: Guest 1 Lav
Channel 6: Guest 2 Lav
Channel 7: Guest 3 Lav
Channel 8: Guest 4 Lav
Channel 9: Guest 5 Lav
Channel 10: Guest 6 Lav
Channel 11: Producer Lav
Channel 12: Backup Boom

This is one media file with 12 independently addressable
physical audio channels.

It is not inherently 12 separate media files.

It is not inherently 12 separate multicam angles.

It is not necessarily 12 editorial timeline tracks.

The source file may contain embedded metadata describing
its channels, depending on the recording format and
recording device.

Production WAV files can contain Broadcast Wave
metadata and iXML metadata describing properties such
as:

- Recording time reference
- Scene
- Take
- Tape or sound roll
- Track names
- Track indexes
- Microphone identities
- Recording device information
- Channel configuration

The media file is authoritative for intrinsic recording
properties.

The source project is authoritative for how the editor
has chosen to interpret and use those properties.

These are different kinds of authority.

If an editor chooses physical channel 4 and renames
an editorial track to "Host Dialogue," that does not
change the recording's physical channel index.

Similarly, if an editor maps physical channel 4 to
logical channel 1 of a clip, the recording itself has
not changed.

The converter must preserve physical source identity
and logical channel interpretation separately.


==================================================
4. PREMIERE PRO: SOURCE AUDIO INTERPRETATION
==================================================

When audio is imported into Premiere, Premiere creates
a project-level representation of the underlying media.

The user can modify how the audio is interpreted.

USER WORKFLOW:

1. Import the original camera files and external WAV files.
2. Select the relevant audio or audiovisual source clip
   in the Project panel.
3. Open Clip > Modify > Audio Channels.
4. Configure the desired clip audio format.
5. Configure the number of logical audio clips.
6. Map physical media channels to logical clip channels.
7. Confirm the configuration.

Possible audio interpretations include mono, stereo,
multichannel or adaptive configurations, subject to
the source and applicable Premiere controls.

EXAMPLE A: STEREO INTERPRETATION

Original file:
    Physical channel 1 = Microphone A
    Physical channel 2 = Microphone B

Premiere interpretation:
    Logical stereo clip 1:
        Left = Physical channel 1
        Right = Physical channel 2

When placed onto a compatible timeline track, this can
appear as a single stereo audio clip.

EXAMPLE B: DUAL MONO INTERPRETATION

Same original file:

    Logical mono clip 1:
        Physical channel 1

    Logical mono clip 2:
        Physical channel 2

When placed onto a sequence, the same underlying media
can produce two independently editable audio components.

No modification to the physical audio recording is
required.

EXAMPLE C: SELECTIVE MONO INTERPRETATION

Same original file:

    Logical mono clip 1:
        Physical channel 2

Premiere can now use only the second recorded channel
through this interpretation.

The distinction between physical channel number and
logical clip channel number is critical.

Logical channel 1 does not necessarily represent
physical channel 1.

A project reader must inspect the actual channel
mapping rather than assume that their indexes match.

Premiere's source audio configuration generally
determines how media is presented when edited into
a sequence. The reader must also account for existing
sequence instances and any applicable instance-specific
routing or processing.

Do not assume that changing a project-level source
configuration necessarily reproduces every existing
editorial audio instance.


==================================================
5. PREMIERE PRO: MULTICAM CREATION
==================================================

A common Premiere workflow does not require externally
recorded audio to be attached to every individual camera
source clip before multicam creation.

Instead, the user can synchronize the cameras and
external audio within a multicam source sequence.

USER WORKFLOW:

1. Import all camera files and external recordings.
2. Configure the WAV files' audio channel interpretation.
3. Select the corresponding cameras and audio files.
4. Choose Create Multi-Camera Source Sequence.
5. Select a synchronization method.
6. Configure the multicam audio settings.
7. Configure the output audio channel preset.
8. Create the multicam source sequence.
9. Open the resulting source sequence in the timeline.
10. Inspect the video alignment, audio alignment, track
    configuration, muting and routing.
11. Create an editorial sequence using the multicam
    source sequence.

Synchronization methods include:

- Matching timecode
- Matching audio waveforms
- Clip markers
- In points
- Out points

Additional controls exist for grouping camera clips,
handling gaps and applying audio offsets.

Example multicam source sequence:

VIDEO:

V4 = Camera D
V3 = Camera C
V2 = Camera B
V1 = Camera A

AUDIO:

A1 = Production Mix Left
A2 = Production Mix Right
A3 = Boom
A4 = Host Lav
A5 = Guest Lav
A6 = Camera A Scratch
A7 = Camera B Scratch
A8 = Camera C Scratch
A9 = Camera D Scratch

The production recording may exist only once as a
source asset while its various channels appear as
multiple audio components within the sequence.

Premiere establishes synchronization through the
positions and source trims of these clips inside the
sequence.

The video and audio sources do not need to become
one new physical audiovisual file.


==================================================
6. PREMIERE PRO: MULTICAM AUDIO CONFIGURATION
==================================================

Premiere's multicam creation audio setting determines
how the source sequence exposes its audio during
multicam editing.

The major configurations are:

A. CAMERA 1

This configuration uses a fixed audio arrangement
while allowing multicamera video editing.

When only audiovisual camera clips are selected,
audio associated with the first video angle is enabled
and other camera audio is muted.

When separately recorded audio-only files are included,
Premiere can prioritize those files on the upper audio
tracks while muting linked camera audio below.

The source sequence can route independent audio
channels through separate outputs, up to the documented
32-channel limit for this configuration.

This is particularly useful for:

- Interviews
- Podcasts
- Panel shows
- Reality programming
- Productions using an independent sound recorder

The purpose is to allow video angles to change without
automatically replacing production sound.

In this configuration, the audio component is not
multicam-enabled in the same way as the video component.

Therefore, Premiere's audio-follows-video behavior is
not supported for the resulting audio arrangement.

B. ALL CAMERAS

This configuration enables audio from the selected
source clips across the multicam.

It can expose multiple active audio channels through
the source sequence.

The documented creation workflow supports up to 32
active audio channels.

Like Camera 1 mode, this configuration does not make
audio automatically switch with the video angle.

It is useful when audio from several cameras or
recordings must remain independently available.

However, having all audio enabled is not equivalent
to ensuring that every microphone is correctly mixed.

Track routing, gain, muting and output assignment
still matter.

C. SWITCH AUDIO

This configuration enables multicam switching for
audio as well as video.

When audio-follows-video is enabled during editing,
selecting a new camera can also select its associated
audio.

Premiere maps multi-mono source audio into an adaptive
audio structure for this workflow.

Separately selected audio-only clips can receive
corresponding empty video tracks within the source
sequence to support its angle organization.

This demonstrates that an audio-only source can
participate in Premiere's multicam angle structure
without containing actual video.

Switch Audio is suitable when the intended audio
source changes with the selected camera.

It is often less desirable for productions where a
dedicated external recorder must provide consistent
dialogue regardless of camera selection.


==================================================
7. PREMIERE PRO: AUDIO CHANNEL PRESETS
==================================================

The multicam audio setting and audio channel preset
are separate decisions.

The multicam audio setting determines the intended
routing and switching behavior.

The audio channel preset determines how the resulting
audio outputs are presented as clips.

Available presets include:

- Automatic
- Mono
- Stereo
- 5.1
- Adaptive

EXAMPLE:

A multicam source sequence exposes 12 independent
audio outputs.

A mono configuration can expose those outputs as
independent mono audio components.

A stereo configuration can organize them into
stereo pairs.

An adaptive configuration can expose multiple
channels through a wider audio component.

The same underlying source sequence can therefore
present very different editorial audio structures
depending on its output configuration.

A converter must preserve:

- The multicam audio mode
- The underlying source channels
- The logical clip channel mappings
- The internal sequence track types
- The output assignments
- The resulting editorial audio format

Reading only the selected camera angle is insufficient.


==================================================
8. PREMIERE PRO: INTERNAL SEQUENCE AUDIO ROUTING
==================================================

A Premiere audio signal may pass through several
distinct stages before reaching the editorial sequence.

Example:

Original WAV physical channel 7
    -> Logical mono clip channel 1
    -> Source sequence audio track A4
    -> Track processing
    -> Assigned source sequence output channel 4
    -> Nested audio component
    -> Editorial sequence audio track A2
    -> Editorial clip processing
    -> Editorial track processing
    -> Editorial sequence mix

The following indexes are potentially different:

- Physical media channel number
- Logical clip channel number
- Source sequence audio track number
- Source sequence output channel number
- Editorial sequence audio track number

For example:

Physical WAV channel 7 may be routed through
source sequence track A4, assigned to sequence
output channel 4, and placed on editorial track A2.

None of these numbers should be assumed equivalent.

A Premiere project reader must resolve the complete
routing relationship.

The presence of an audio track inside a source
sequence does not guarantee that it is audible
in the parent sequence.

The track might be:

- Muted
- Routed to an unselected output
- Routed through a submix
- Excluded by the multicam audio configuration
- Suppressed by another routing or processing decision

The reader must distinguish an available source
from an active source.


==================================================
9. PREMIERE PRO: EDITORIAL MULTICAM INSTANCES
==================================================

The multicam source sequence is the reusable source.

An editorial sequence contains instances of that source.

Multiple instances can reference the same multicam
source sequence while using different:

- Timeline positions
- Source in points
- Source out points
- Video angle selections
- Available audio selections
- Audio component mappings
- Audio clip gain
- Effects
- Keyframes
- Enabled states
- Linked audio/video relationships

Example:

Multicam source sequence:
    Gameplay Scene 2

Editorial instance 1:
    Video = Camera A
    Audio = Host Lav
    Source time = 00:10:00

Editorial instance 2:
    Video = Camera B
    Audio = Guest Lav
    Source time = 00:10:05

Editorial instance 3:
    Video = Camera C
    Audio = Host Lav
    Source time = 00:10:10

The exact implementation of these audio selections
depends on how the Premiere source sequence was built.

They may be represented as independently exposed
nested audio components, audio angle selections,
directly placed audio clips or channel-remapped
clip instances.

The converter must inspect the actual implementation
rather than infer it from the clip's displayed name.

Changing one editorial instance must not inadvertently
change every instance referencing the same source
sequence.


==================================================
10. PREMIERE PRO: MERGED CLIPS AND CLIP LINKING
==================================================

Premiere also offers additional audio synchronization
and association workflows.

A. MERGE CLIPS

The user can select one video clip and one or more
external audio clips and create a merged project item.

This is a source-like representation of associated
audio and video.

The component media remain distinct underlying assets.

Merged clips have documented limitations involving
channel mapping, interchange and other functionality.

They should not be assumed equivalent to either
Premiere multicam source sequences or Resolve's
native source audio synchronization.

A converter must explicitly identify a merged clip
rather than misclassify it as ordinary media or
a multicam source sequence.

B. TIMELINE SYNCHRONIZATION

The user can place independent video and audio clips
on a timeline and synchronize their positions.

This establishes temporal alignment between those
particular instances.

It does not inherently create a reusable source-level
audio association.

C. LINK CLIPS

The user can link audio and video instances so they
can be moved, selected or edited together.

Linking is not synchronization analysis.

Linking does not prove that the clips are aligned.

Linking does not automatically establish a permanent
source-media audio relationship.

These operations must be distinguished:

Synchronize = Establish temporal alignment.

Link = Establish an editorial association between
instances.

Merge = Create a reusable composite project item
from component sources.

Multicam = Establish a multi-angle source container.

Audio channel mapping = Determine which physical
audio channels are presented or used.

They may operate together but represent different
functional relationships.


==================================================
11. DAVINCI RESOLVE: MEDIA POOL AUDIO SYNC
==================================================

Resolve supports synchronizing external audio directly
to a video clip at the Media Pool level.

This is one of the most important distinctions from
the traditional Premiere multicam source-sequence
workflow.

USER WORKFLOW:

1. Import all cameras and external audio recordings.
2. Organize the corresponding recordings into bins.
3. Select matching video and audio files or the
   relevant bin.
4. Choose Auto Sync Audio.
5. Select the synchronization method.
6. Configure whether embedded camera audio is retained.
7. Configure whether video metadata is retained.
8. Perform synchronization.
9. Open the synchronized camera clip.
10. Inspect its audio configuration and verify playback.

Synchronization can be based on:

- Timecode
- Matching audio waveforms
- Manual alignment through the relevant tools

Resolve can establish a reusable relationship between
a video source and a separately recorded audio source.

Example:

Camera_A.mov
    Original video source:
        Camera_A.mov

    Original embedded audio:
        Camera_A.mov channels 1 and 2

    Associated external audio:
        SCENE_01_AUDIO.wav

    Synchronization relationship:
        External audio position relative to camera video

    Exposed audio channels:
        Determined by sync options and Clip Attributes

The underlying WAV file is still a separate recording.

Resolve has not physically embedded the WAV into
the original camera file.

Instead, the synchronized Media Pool clip can behave
as an audiovisual source that exposes audio associated
with a separate recording.

When the user inserts that synchronized source into
a timeline, the associated external audio can
accompany the camera video.

When a synchronized source is subsequently used
inside a multicam, the multicam can inherit access
to those associated audio channels, depending on
its audio configuration.

This is why the source-level relationship matters
for a converter attempting to reproduce that
particular Resolve workflow.


==================================================
12. DAVINCI RESOLVE: REPLACE VS. RETAIN AUDIO
==================================================

Resolve's source audio synchronization can produce
different results depending on whether original
embedded audio is retained.

A. REPLACE EMBEDDED AUDIO

Example:

Before synchronization:

Camera_A.mov
    Video = Camera A
    Audio channel 1 = Camera scratch left
    Audio channel 2 = Camera scratch right

After synchronization:

Camera_A.mov
    Video = Camera A
    Associated audio = External production WAV

The synchronized clip's available audio configuration
can now use the externally recorded production sound
instead of the original camera audio.

The original camera file has not been modified.

B. RETAIN EMBEDDED AUDIO

Example:

Camera_A.mov
    Video = Camera A
    Embedded channel 1 = Camera scratch left
    Embedded channel 2 = Camera scratch right
    Associated external audio = Production WAV

The synchronized Media Pool clip retains access
to both the original camera recording and external
production audio.

Depending on the channel configuration, these sources
can appear as separate audio tracks or components
when the synchronized clip is inserted into a timeline.

This creates a potentially different channel indexing
structure from the external WAV alone.

For example:

Logical source channel 1:
    Camera embedded channel 1

Logical source channel 2:
    Camera embedded channel 2

Logical source channel 3:
    External WAV physical channel 1

Logical source channel 4:
    External WAV physical channel 2

The actual numbering must be determined from the
native configuration. The above is illustrative.

An application cannot safely assume that source
channel 4 of the synchronized video clip means
physical channel 4 of the external WAV.

The association between logical and physical channels
must be resolved explicitly.

C. MULTIPLE EXTERNAL RECORDINGS

Resolve can associate multiple overlapping external
recordings during certain timecode synchronization
workflows.

Preferences can affect whether it selects one
matching recording or includes multiple matches.

Therefore, a synchronized video source should not
be modeled as having exactly one possible external
audio association.

The model must support one-to-many relationships
when required by the source project.


==================================================
13. DAVINCI RESOLVE: CLIP ATTRIBUTES
==================================================

Resolve's Clip Attributes controls determine how the
source clip's audio channels are interpreted.

USER WORKFLOW:

1. Select the relevant source clip.
2. Right-click and open Clip Attributes.
3. Select the Audio tab.
4. Configure the audio format.
5. Configure the number of audio tracks.
6. Select the appropriate source channel for each
   logical channel or track.
7. Confirm.
8. Inspect the source or place it into a timeline.

Possible configurations include:

- Mono
- Stereo
- Surround
- Adaptive

Example original audio:

Physical channel 1 = Host Lav
Physical channel 2 = Guest Lav

Stereo interpretation:

Logical stereo track 1:
    Left = Physical channel 1
    Right = Physical channel 2

Dual mono interpretation:

Logical mono track 1:
    Physical channel 1

Logical mono track 2:
    Physical channel 2

Selective mono interpretation:

Logical mono track 1:
    Physical channel 2

These are different interpretations of the same
underlying source recording.

Clip Attributes does not need to create new physical
audio files to expose independent microphones.

Resolve also allows source channels to be left
unassigned in supported configurations.

A converter must preserve deliberate channel omissions
rather than populate every available channel
automatically.


==================================================
14. DAVINCI RESOLVE: MULTICAM CREATION WORKFLOWS
==================================================

Resolve has multiple legitimate methods of building
an audio-synchronized multicam.

METHOD A:
SYNC EXTERNAL AUDIO TO CAMERA SOURCES FIRST

This is the workflow particularly relevant when the
intended Resolve multicam must inherit each camera's
associated audio.

1. Import camera footage.
2. Import external WAV recordings.
3. Synchronize the external audio to relevant
   camera sources in the Media Pool.
4. Verify the synchronized source clips.
5. Configure Clip Attributes as required.
6. Select the synchronized camera source clips.
7. Choose Create New Multicam Clip Using Selected Clips.
8. Configure the angle synchronization method.
9. Configure the multicam audio mode.
10. Create the multicam.
11. Insert it into an editorial timeline.
12. Verify camera and audio channel selections.

The camera sources already carry reusable audio
associations before multicam construction.

METHOD B:
CREATE MULTICAM WITH AN INDEPENDENT AUDIO SOURCE

1. Import the camera files.
2. Import the external WAV recording.
3. Select the relevant cameras and WAV.
4. Create a multicam clip.
5. Synchronize using timecode, waveforms or another
   suitable method.
6. Configure the multicam audio mode.
7. Use the external recording as the intended audio
   angle or reference source.
8. Verify editorial playback and channel access.

In this workflow, the external audio can exist as
an independent audio-only multicam angle.

It does not need to be individually attached to every
camera source.

Resolve 20 introduced a dedicated reference audio
configuration that facilitates this arrangement.

METHOD C:
MANUALLY BUILD A SYNCHRONIZED TIMELINE

1. Create an ordinary timeline.
2. Place camera clips on separate video tracks.
3. Place corresponding audio clips.
4. Establish synchronization through timecode,
   waveform alignment or manual positioning.
5. Verify that the footage and audio are aligned.
6. Convert the timeline into a multicam clip using
   the appropriate audio configuration.

Resolve supports converting ordinary timelines into
multicam clips.

This operation is not simply renaming a timeline.

The resulting object becomes a native multicam
source rather than an ordinary editorial timeline.

If the original synchronized timeline also needs
to remain accessible as an ordinary timeline,
duplicate it before conversion.

This is relevant when translating Premiere source
sequences because their internal arrangement can
resemble a synchronized Resolve timeline.

However, reproducing that arrangement alone is
not sufficient. The final native object must also
have correct multicam audio behavior.


==================================================
15. DAVINCI RESOLVE: HISTORICAL MULTICAM AUDIO
==================================================

Resolve's multicam audio behavior has changed across
software versions.

The converter must not assume that all Resolve
versions use the same audio exposure model.

BEFORE RESOLVE 19.1:

A common multicam audio representation combined an
angle's audio channels into an adaptive audio
structure.

An angle containing several independent channels
could appear in the editorial timeline as one
adaptive audio clip.

This retained a multichannel signal but did not
provide the same immediate source-channel workflow
that was introduced later.

RESOLVE 19.1:

Blackmagic introduced native source audio channel
access for multicam clips.

The multicam could expose the individual tracks
and channels of its underlying source angle rather
than requiring the legacy adaptive arrangement.

Resolve 19.1 also introduced convenient selection
of alternative mono source channels directly
from timeline clips and the Inspector.

RESOLVE 20:

Blackmagic introduced the Reference Audio/Angle 1
multicam configuration.

This provides a dedicated fixed audio source that
can remain consistent across video angle changes.

RESOLVE 21:

The documented multicam audio configurations include:

- Source Audio Channels
- Reference Audio
- Adaptive Tracks
- All Angles

A converter should inspect which mode is actually
used by the input project and generate an appropriate
native equivalent supported by the target version.

Do not use a legacy adaptive multicam representation
for every project simply because it is easier to
serialize.


==================================================
16. DAVINCI RESOLVE: SOURCE AUDIO CHANNELS MODE
==================================================

In Source Audio Channels mode, the multicam provides
access to the underlying audio tracks and channels
of its source angle.

Example:

Multicam:
    Angle 1 = Camera A
    Angle 2 = Camera B
    Angle 3 = Camera C

Camera A has synchronized production audio with:

    Source channel 1 = Mix Left
    Source channel 2 = Mix Right
    Source channel 3 = Boom
    Source channel 4 = Host Lav
    Source channel 5 = Guest Lav

When the editor uses a suitable mono multicam audio
component in the editorial timeline, Resolve can
provide access to alternative source channels.

The editor can change the chosen microphone without
necessarily changing the video angle.

If Camera A is the underlying audio source:

Editorial audio instance:
    Audio angle = Camera A
    Source channel = Host Lav

The editor may change this to:

    Audio angle = Camera A
    Source channel = Boom

The audio angle has not changed.

The underlying media identity has not changed.

The timeline clip's position and duration do not
need to change.

Only its source-channel selection has changed.

This is a fundamentally different operation from
switching between multicam angles.

The converter must preserve that distinction.


==================================================
17. DAVINCI RESOLVE: REFERENCE AUDIO MODE
==================================================

Resolve 20 introduced the ability to specify a
reference audio source for a multicam clip.

When constructing a multicam using this mode:

- Resolve identifies the first audio-only angle
  as the reference source when one exists.

- If no audio-only angle exists, the first angle
  supplies the reference audio.

The reference audio remains available independently
of the selected video angle.

Example:

Multicam video angles:

    Angle 1 = Camera A
    Angle 2 = Camera B
    Angle 3 = Camera C
    Angle 4 = Camera D

Independent production audio:

    SCENE_01_AUDIO.wav

Reference audio channels:

    Channel 1 = Mix Left
    Channel 2 = Mix Right
    Channel 3 = Boom
    Channel 4 = Host Lav
    Channel 5 = Guest Lav

Editorial clip 1:

    Video angle = Camera A
    Audio source = Reference audio
    Selected audio channel = Host Lav

Editorial clip 2:

    Video angle = Camera D
    Audio source = Reference audio
    Selected audio channel = Host Lav

Editorial clip 3:

    Video angle = Camera B
    Audio source = Reference audio
    Selected audio channel = Guest Lav

The selected camera changes.

The reference audio recording does not change.

The selected microphone can change independently.

This is a particularly useful architecture for:

- Panel shows
- Interviews
- Podcasts
- Multicamera comedy productions
- Game shows
- Reality television
- Productions using a dedicated multichannel recorder

It is conceptually similar to the intended behavior
of a Premiere Camera 1 multicam using externally
recorded production audio.

However, the internal representations are not
necessarily identical.

Premiere may expose routed sequence outputs.

Resolve may expose the channels of the reference
audio source.

The converter must translate the audio behavior,
not merely translate the name of the mode.

A Premiere source sequence that mixes or processes
several independent audio recordings cannot always
be represented by one Resolve reference audio angle
without additional routing or structural decisions.


==================================================
18. DAVINCI RESOLVE: ADAPTIVE TRACKS MODE
==================================================

Adaptive audio tracks can carry multiple channels
within one audio track or clip representation.

Example:

Adaptive audio clip:
    Channel 1 = Mix Left
    Channel 2 = Mix Right
    Channel 3 = Boom
    Channel 4 = Host Lav
    Channel 5 = Guest Lav

All five channels may be available through one
multichannel audio component.

An adaptive clip is not necessarily a stereo mixdown.

It can retain separate channels internally.

However, it does not necessarily provide the same
editorial workflow as individual mono audio clips
using native source-channel selection.

The converter must distinguish:

- Multichannel audio retained internally
- Individual channels exposed independently
- Channels combined into a stereo mix
- Channels actually audible through output routing

These are not equivalent.

A converted project can retain all recorded audio
channels in an adaptive clip while still failing
to preserve the original editorial audio workflow.


==================================================
19. DAVINCI RESOLVE: ALL ANGLES AUDIO MODE
==================================================

The Resolve 21 documentation describes an All Angles
audio configuration.

This configuration provides audio tracks from
multiple multicam angle sources.

Example:

Camera A:
    4 audio tracks

Camera B:
    5 audio tracks

Combined multicam audio availability:
    9 audio tracks

This configuration differs from exposing the channels
of only the selected audio angle.

It can be useful when independent audio sources
from several angles must remain accessible.

The converter should distinguish All Angles from
Source Audio Channels and Reference Audio.

It should not assume that every audio track contained
inside the multicam must be active simultaneously.

The project must preserve actual editorial usage,
including muted, unselected or unused sources.


==================================================
20. DAVINCI RESOLVE: AUDIO ANGLES VS. CHANNELS
==================================================

This is one of the most important distinctions in
the entire conversion system.

An AUDIO ANGLE identifies an audio source within
the multicam angle structure.

An AUDIO CHANNEL identifies a signal available
within that underlying source.

Example:

Multicam angle 1:
    Camera A
    Embedded stereo scratch audio

Multicam angle 2:
    Camera B
    Embedded stereo scratch audio

Multicam angle 3:
    External recorder
    12 production audio channels

The editor should be able to select:

    Audio angle 3
    Physical source channel 4

That is not the same as:

    Audio angle 4

A converter must never create 12 artificial multicam
angles simply because a WAV contains 12 microphones.

A legitimate audio-only angle can contain multiple
independently selectable audio channels.

The distinction also applies to UI menus.

A Resolve multicam angle-selection menu may display:

    Camera A
    Camera B
    External Recorder

The audio source-channel menu may display:

    Mix Left
    Mix Right
    Boom
    Host Lav
    Guest Lav

These menus perform different operations.

Renaming multicam angles to microphone names does
not reproduce native source-channel accessibility.

Even if the resulting menu looks superficially
correct, the project architecture is incorrect
if the microphone channels have become fabricated
angle identities.


==================================================
21. DAVINCI RESOLVE: EDITORIAL AUDIO CHANNEL SELECTION
==================================================

Beginning with Resolve 19.1, compatible mono audio
timeline clips can expose alternative source channels
directly in the editorial interface.

USER WORKFLOW ON MACOS:

1. Place the relevant synchronized source or multicam
   into an editorial timeline.
2. Select a compatible mono audio component.
3. Right-click the audio component.
4. Locate the Audio Channel submenu.
5. Select the required underlying source channel.

A faster interaction is Command + right-click on
the relevant audio clip.

Alternative source channels can also be accessed
through the File Inspector's audio configuration
for supported clips.

Example:

Audio Channel:

    1 - MixL
    2 - MixR
    3 - Boom
    4 - Host Lav
    5 - Guest Lav

The available microphone names may originate from
embedded source audio metadata and the native
source-channel configuration.

This functionality is particularly important because
the editor can replace the audio source of a particular
clip instance while preserving its editorial placement.

Example:

Before:

    Timeline position = 00:05:12:00
    Duration = 4 seconds
    Source recording = SCENE_01_AUDIO.wav
    Selected channel = Host Lav

After:

    Timeline position = 00:05:12:00
    Duration = 4 seconds
    Source recording = SCENE_01_AUDIO.wav
    Selected channel = Boom

The change should affect that instance rather than
globally replacing the microphone throughout the
entire project.

A native project writer must preserve the conditions
required for this functionality to remain available.


==================================================
22. STEREO, MONO, AND LEFT/RIGHT SELECTIONS
==================================================

A stereo source and two independent mono microphones
can contain the same number of physical channels
while representing very different editorial intentions.

Example:

Stereo file:
    Physical channel 1 = Left
    Physical channel 2 = Right

If these channels represent a genuine stereo image,
preserving the stereo relationship may be necessary.

If these channels represent two independent microphones,
the editor may choose to interpret them as dual mono.

Another production workflow may have multiple named
audio identities, each associated with two independently
addressable recorded channels.

Illustrative example:

    Host L
    Host R
    Guest 1 L
    Guest 1 R
    Guest 2 L
    Guest 2 R

A production containing 12 named audio identities
may expose approximately 24 mono channel selections,
depending on the actual source layout and interpretation.

The converter must not assume that L and R are
interchangeable.

It must not assume that selecting the left channel
and right channel produces identical audio.

It must not collapse them merely because their
microphone labels are similar.

Example:

Editorial segment 1:
    Host microphone
    Physical channel 3

Editorial segment 2:
    Host microphone
    Physical channel 4

Editorial segment 3:
    Host microphone
    Physical channel 3

The microphone identity remains Host throughout.

The physical channel selection changes between
editorial instances.

This might occur because:

- One recorded channel is cleaner.
- One channel clips during part of the recording.
- A safety recording has different gain.
- The channels contain different signals.
- The editor deliberately selects one side.
- The production recording uses a particular
  channel arrangement.

The converter must preserve the actual selection
rather than infer a preferred microphone channel.

The left/right output position must also be
distinguished from the selected input channel.

Selecting the source's left channel does not mean
the resulting mono dialogue should necessarily
play only through the left speaker.

Source-channel selection determines which signal
is read.

Panning determines how that signal is distributed
across the output sound field.

These are separate operations.


==================================================
23. SYNCHRONIZATION VS. TIMELINE PLACEMENT
==================================================

Synchronization establishes a shared temporal
relationship between independent recordings.

Timeline placement establishes where an instance
appears within a particular sequence or timeline.

Example:

Camera A:
    Recording starts at 10:00:05

External WAV:
    Recording starts at 10:00:00

At the first frame of Camera A, the corresponding
audio is five seconds into the WAV.

Therefore:

    Camera local source time 0
    corresponds to
    WAV local source time 5 seconds

If Camera A starts at multicam position 20 seconds,
the converter must preserve the relationship between
the camera and WAV at that position.

The audio file's source time does not reset simply
because the clip is placed at a different timeline
position.

For ordinary forward playback, a simplified
source-time calculation is:

    SourceTime =
        SourceIn + (TimelineTime - TimelineStart)

For a synchronized camera-to-audio relationship:

    ExternalAudioTime =
        CameraSourceTime + AudioSyncOffset

For the example above:

    ExternalAudioTime =
        CameraSourceTime + 5 seconds

Real implementations must also account for:

- Different source time origins
- Different frame rates
- Drop-frame timecode
- Subframe audio timing
- Audio sample rates
- Source trims
- Recording discontinuities
- Speed changes
- Retiming
- Reverse playback
- Multiple recordings
- Gaps
- Native time representation

Use exact rational or integer-based time
representations where practical.

Do not repeatedly convert everything to rounded
floating-point frame positions.

Audio precision and video frame precision are
not always identical.

The reader must preserve the resolved alignment
already present in the source project.

It should not automatically perform waveform
synchronization again when a valid alignment
already exists.

Re-synchronization can overwrite deliberate
editorial adjustments.


==================================================
24. WHY PREMIERE AUDIO CAN BE HARDER TO TRANSLATE
    INTO RESOLVE
==================================================

The problem is not that Resolve is incapable of
handling the audio.

The problem is that the Premiere project may express
the audio relationship through a source sequence's
internal routing rather than through Resolve's
native source-channel model.

Example Premiere structure:

Gameplay Scene 2:

    V1 = Camera A
    V2 = Camera B
    V3 = Camera C

    A1 = Host Lav
    A2 = Guest Lav
    A3 = Boom

    Output 1 = Host Lav
    Output 2 = Guest Lav
    Output 3 = Boom

The editorial sequence references the multicam and
its audio outputs.

A naive Resolve conversion might produce:

Gameplay Scene 2:

    Angle 1 = Camera A
    Angle 2 = Camera B
    Angle 3 = Camera C

It might also place three audio clips inside the
multicam's internal timeline.

However, this does not guarantee:

- The correct underlying audio source relationship.
- The correct multicam audio configuration.
- The correct reference audio designation.
- The correct exposure of native source channels.
- The correct editorial audio component references.
- Correct audio playback.

The converter must determine what Premiere's
sequence outputs represent.

For example:

Premiere output channel 2 may actually be:

    WAV physical channel 9
    routed through source sequence audio track 4
    with a particular source offset

Resolve must recreate the equivalent underlying
signal and synchronization.

It cannot assume that Premiere output channel 2
should become Resolve physical source channel 2.

That would preserve an index while potentially
changing the microphone.

This is a semantic translation problem.


==================================================
25. WHY AUDIO MAY BE PRESENT BUT NOT AUDIBLE
==================================================

A converted Resolve project can show audio media
in the Media Pool and still produce silent
editorial multicam clips.

Possible causes include:

1. The editorial audio instance references an
   incorrect multicam source object.

2. The multicam's internal audio exists but is not
   exposed by its selected audio configuration.

3. The source camera lacks the expected external
   audio association.

4. The designated reference audio source is missing
   or incorrect.

5. The selected audio angle does not contain the
   requested source channels.

6. The editorial instance refers to an output
   channel that does not exist.

7. The source channel mapping uses an incorrect
   physical channel index.

8. The selected channel contains silence.

9. The requested source time is outside the valid
   audio recording range.

10. The clip or track is muted or disabled.

11. The audio is routed to an incorrect Fairlight bus.

12. The target track format is incompatible with
    the intended audio presentation.

13. The project contains incomplete or inconsistent
    native audio references.

14. The expected audio selection was represented
    as an angle instead of a channel.

15. Media relinking restored the file location but
    not the necessary project-level relationships.

16. A channel index was interpreted incorrectly
    because of zero-based and one-based numbering.

17. Incorrect source or timeline timebases place
    the audio outside the expected playback region.

The converter must validate the complete signal
path rather than treating a visible waveform,
online media status or populated timeline as
conclusive evidence of correct audio.


==================================================
26. WHY SOURCE METADATA MUST REMAIN NATIVE
==================================================

The original audio recording may contain microphone
names and other identifying information.

For example:

    3A-002.wav

The original media may contain metadata identifying
recorded tracks and channels.

When Resolve imports or relinks the original
recording, its native media ingestion can expose
that metadata when supported.

The converter should preserve the original media
identity so the application can perform this
process normally.

The converter should not solve missing channel names
by automatically creating artificial WAV aliases,
duplicate media records or microphone-specific
multicam angles.

If the user directly imports the original WAV and
Resolve displays the correct microphone names, but
the converted multicam displays generic channel
names, several possibilities must be investigated:

- The converted project does not expose the
  same native source audio structure.

- The multicam is exposing synthetic output
  channels rather than the underlying recording.

- The source association is missing or incomplete.

- The audio metadata has not been hydrated or
  refreshed after relinking.

- The channel configuration references an
  intermediate object instead of the physical
  source recording.

- The target version does not propagate metadata
  through the generated structure as expected.

The actual cause must be established through
native fixture comparisons.

Do not assume that metadata is necessarily missing
from the recording.

Do not assume that copying microphone names into
unrelated project fields repairs the relationship.

The objective is native functionality, not merely
correct-looking labels.


==================================================
27. SOURCE METADATA VS. EDITORIAL METADATA
==================================================

There must be a clear separation between intrinsic
source properties and editor-created project data.

SOURCE MEDIA IS AUTHORITATIVE FOR:

- Physical channel count
- Audio sample rate
- Bit depth
- Media duration
- Embedded time reference
- Native microphone/channel names
- Supported embedded recording metadata

THE SOURCE PROJECT IS AUTHORITATIVE FOR:

- Source clip interpretation
- Editorially assigned names
- Logical channel mapping
- Selected physical channels
- Synchronization relationships
- Deliberate synchronization adjustments
- Multicam membership
- Angle ordering
- Audio routing
- Timeline placements
- Source trims
- Track layouts
- Clip-level selections
- Intentional audio processing
- Muting
- Panning
- Gain
- Effects
- Keyframes

When a source project deliberately overrides a
recording's interpretation, preserve the override
without modifying the intrinsic source metadata.

When the original media is unavailable, preserve
known references and project-defined mappings.

Do not invent missing intrinsic media properties.

Allow the target application to resolve and hydrate
available media information during relinking.

If verified native metadata hydration is required,
implement it explicitly and validate it against
a natively created project.


==================================================
28. PROPOSED INTERMEDIATE REPRESENTATION
==================================================

A bidirectional conversion application should not
use either Premiere's or Resolve's native project
structure as its sole universal data model.

It should represent the underlying relationships
independently.

Suggested conceptual objects:

MEDIA_ASSET

    asset_id
    original_file_path
    original_file_name
    media_type
    source_start_time
    duration
    video_frame_rate
    audio_sample_rate
    physical_audio_channel_count
    embedded_audio_metadata
    available_media_metadata
    offline_or_online_state

SOURCE_CLIP

    source_clip_id
    media_asset_id
    project_display_name
    source_interpretation
    logical_audio_components
    project_metadata_overrides
    source_in
    source_out

PHYSICAL_AUDIO_CHANNEL

    media_asset_id
    physical_channel_index
    embedded_channel_name
    channel_role_if_known
    source_stream_identity

LOGICAL_AUDIO_COMPONENT

    component_id
    source_clip_id
    channel_format
    logical_channel_count
    logical_to_physical_channel_mapping

AUDIO_SYNC_ASSOCIATION

    association_id
    video_source_clip_id
    audio_source_clip_id
    synchronization_offset
    synchronization_timebase
    valid_source_time_range
    source_channel_mapping
    retain_embedded_audio
    metadata_override_policy

MULTICAM_SOURCE

    multicam_id
    display_name
    timebase
    start_timecode
    duration
    angle_definitions
    audio_configuration
    reference_audio_source_if_applicable
    internal_routing_relationships

MULTICAM_ANGLE

    angle_id
    multicam_id
    angle_order
    display_name
    source_clip_instances
    source_time_mappings
    available_audio_sources
    angle_audio_routing

SEQUENCE_AUDIO_OUTPUT

    output_id
    source_sequence_id
    output_channel_index
    contributing_track_routes
    channel_format
    processing_relationships

EDITORIAL_TIMELINE

    timeline_id
    display_name
    timebase
    start_timecode
    track_definitions
    video_instances
    audio_instances
    bus_and_output_configuration

EDITORIAL_CLIP_INSTANCE

    instance_id
    parent_timeline_id
    referenced_source_id
    referenced_source_type
    timeline_start
    timeline_duration
    source_in
    source_out
    selected_video_angle
    selected_audio_angle
    selected_audio_component
    selected_physical_channel
    selected_sequence_output
    instance_channel_override
    audio_gain
    audio_pan
    effects
    keyframes
    enabled_state
    linked_instance_relationships

These are proposed semantic objects.

They are not assertions about the actual names of
fields in PRPROJ, DRP or DRT serialization.

The implementation should use native project
inspection to determine how these relationships
must be read and written in each format.


==================================================
29. AUDIO ROUTING AS A GRAPH
==================================================

The safest conceptual representation is an audio
routing graph rather than a simple track-number map.

A simple mapping might incorrectly assume:

    Premiere A4 = Resolve A4

Instead, resolve the actual signal path.

Example:

Original WAV physical channel 9
    -> Premiere logical mono component 3
    -> Premiere source sequence track A4
    -> Premiere source sequence output 2
    -> Editorial instance
    -> Editorial audio track A7

The Resolve equivalent might be:

Original WAV physical channel 9
    -> Native reference audio source
    -> Multicam audio component
    -> Editorial mono source-channel selection
    -> Editorial audio track A7

The native representations differ.

The intended source signal remains the same.

For more complex projects, the graph may contain
multiple contributing sources.

Example:

    Boom microphone
        -> Gain adjustment
        -> Submix

    Host microphone
        -> Compression
        -> Submix

    Submix
        -> Multicam source output
        -> Editorial clip

This output cannot always be represented as a
single physical source-channel selection.

The target writer may need to reproduce additional
native routing, processing or container structures.

The converter must distinguish a direct source
reference from a processed composite audio signal.

Do not simplify a processed mix into an arbitrary
single source channel.


==================================================
30. PREMIERE TO RESOLVE CONVERSION PROCEDURE
==================================================

STEP 1:
READ THE COMPLETE PREMIERE PROJECT

Identify:

- Original media assets
- Source clips
- Audio interpretations
- Merged clips
- Audio and video clip instances
- All sequences
- Multicam source sequences
- Ordinary nested sequences
- Editorial sequences
- Audio channel mappings
- Track and output assignments
- Per-instance overrides
- Audio processing
- Referenced dependencies

STEP 2:
IDENTIFY ACTUAL MULTICAM AUDIO BEHAVIOR

Determine whether each Premiere multicam uses:

- Fixed production audio
- Audio from the first camera
- Independent audio from multiple sources
- Audio switching with camera angles
- Adaptive audio output
- Multiple independent output channels
- Composite or processed audio routing

Do not classify based only on a sequence's name.

STEP 3:
RESOLVE THE ORIGINAL SIGNAL SOURCES

For every active audio component:

- Identify the underlying physical media asset.
- Identify the actual physical channel or channels.
- Resolve the source in point.
- Resolve the multicam alignment.
- Resolve any instance-specific channel selections.
- Resolve the track and output routing.

STEP 4:
CONSTRUCT RESOLVE MEDIA POOL SOURCES

Preserve:

- Original media identity
- File references
- Source properties
- Source interpretation
- Native relinking behavior

STEP 5:
RECREATE AUDIO SYNCHRONIZATION RELATIONSHIPS

When necessary for the chosen Resolve representation,
construct the equivalent external audio associations.

Where a fixed independent production recording
provides an equivalent native reference audio
workflow, use that structure instead.

Do not attach every WAV to every camera indiscriminately.

Do not invent source-level synchronization where
the original editorial behavior does not require it.

STEP 6:
CREATE NATIVE MULTICAM OBJECTS

Construct:

- Real multicam containers
- Correct camera angles
- Correct source ranges
- Correct synchronization
- Correct audio configuration
- Correct reference audio or angle relationships
- Correct channel exposure

STEP 7:
CREATE EDITORIAL TIMELINES

Preserve:

- Video placements
- Audio placements
- Trims
- Source times
- Multicam references
- Video angle selections
- Audio angle selections
- Physical channel selections
- Per-instance overrides
- Linked relationships
- Track layouts
- Gain
- Pan
- Supported effects and keyframes

STEP 8:
VALIDATE THE GENERATED PROJECT

Confirm that:

- The project opens.
- Media relinks.
- Multicam sources are present.
- Intended editorial timelines are selectable.
- Multicam angles are switchable.
- Audio is audible.
- Correct microphones are selected.
- Native source-channel menus are available where
  required.
- Channel names are preserved where supported.
- Camera switching behaves as intended.
- Audio and video remain synchronized.


==================================================
31. RESOLVE TO PREMIERE CONVERSION PROCEDURE
==================================================

STEP 1:
READ THE COMPLETE RESOLVE PROJECT

Identify:

- Original media
- Media Pool clips
- Clip Attributes
- Synchronized audio associations
- Embedded and external channel mappings
- Multicam objects
- Multicam audio modes
- Reference audio
- Angle definitions
- Editorial timelines
- Per-instance source channel selections
- Fairlight routing
- Audio processing

STEP 2:
RESOLVE THE SOURCE AUDIO GRAPH

For each Resolve multicam audio instance:

Determine:

- Which audio source is active?
- Is the source attached to a camera?
- Is the source an independent audio-only angle?
- Is reference audio being used?
- Which underlying physical channel is selected?
- Does the clip expose several channels?
- Are multiple signals combined?
- What timing relationship applies?

STEP 3:
CREATE PREMIERE SOURCE CLIPS

Create the appropriate source references and audio
interpretations without unnecessarily duplicating
physical media.

Preserve the logical mapping to physical channels.

STEP 4:
CREATE PREMIERE MULTICAM SOURCE SEQUENCES

Recreate synchronized camera tracks.

Recreate the relevant audio components as source
sequence audio tracks or another suitable native
Premiere structure.

Translate Resolve's audio configuration into the
Premiere source sequence configuration that most
accurately reproduces the original behavior.

STEP 5:
CONFIGURE PREMIERE SEQUENCE AUDIO OUTPUTS

Ensure that every required independently selectable
audio signal is exposed through an appropriate
native audio representation.

Preserve track routing and processing.

Do not collapse all source audio to stereo unless
the source project intentionally used that behavior.

STEP 6:
RECREATE EDITORIAL INSTANCES

Translate Resolve's native source-channel selections
into the appropriate Premiere channel mappings,
nested audio components or direct audio source
references, depending on the original structure.

Preserve the original selected signal rather than
merely reproducing the Resolve channel index.

STEP 7:
VALIDATE NATIVE PREMIERE BEHAVIOR

Confirm:

- Correct project opening.
- Correct relinking.
- Correct multicam source sequences.
- Correct camera angle selection.
- Correct audio output mapping.
- Correct independent microphone access.
- Correct audio playback.
- Correct synchronization.
- Correct editorial timing.

A successful conversion must preserve the user's
ability to continue editing the project.


==================================================
32. CONCEPTUAL AUDIO MODE TRANSLATION
==================================================

PREMIERE CAMERA 1 WITH EXTERNAL PRODUCTION AUDIO

Potential Resolve equivalent:

    Reference Audio

Conditions:

- One suitable fixed reference source exists.
- Required physical channels remain accessible.
- Source alignment is preserved.
- Internal processing and routing are preserved
  or translated separately.

PREMIERE CAMERA 1 WITH CAMERA-ATTACHED AUDIO

Potential Resolve equivalent:

    Reference Audio using the appropriate first
    angle, or Source Audio Channels with a fixed
    audio angle.

PREMIERE ALL CAMERAS

Potential Resolve equivalent:

    All Angles or another configuration exposing
    the required independent audio sources.

Conditions:

- All intentionally available source signals
  remain accessible.
- Muting and routing are preserved.
- Channel mappings remain correct.

PREMIERE SWITCH AUDIO

Potential Resolve equivalent:

    Source Audio Channels or Adaptive Tracks
    with corresponding audio/video angle behavior.

RESOLVE SOURCE AUDIO CHANNELS

Potential Premiere equivalent:

    Multicam source sequence exposing independently
    routed audio outputs or another native
    source-channel mapping structure.

RESOLVE REFERENCE AUDIO

Potential Premiere equivalent:

    Camera 1 configuration using the corresponding
    fixed production audio source.

RESOLVE ADAPTIVE TRACKS

Potential Premiere equivalent:

    Adaptive source sequence audio components,
    subject to the original channel configuration.

RESOLVE ALL ANGLES

Potential Premiere equivalent:

    All Cameras or independently routed audio
    outputs.

These mappings are starting points.

They are not guaranteed one-to-one equivalences.

The actual translation must be determined by the
source project's complete audio routing graph.

The writer must also account for native channel
limits and unsupported target configurations.


==================================================
33. DIRECT MEDIA VS. MULTICAM MEDIA
==================================================

Not every audio clip in an editorial sequence
belongs to a multicam.

The same project can contain:

- Native multicam audio
- Directly inserted production WAV clips
- Camera embedded audio
- Music
- Sound effects
- Voiceover
- Audio from ordinary nested sequences
- Audio from synchronized source clips
- Audio from compound clips
- Audio from merged clips

Example:

Editorial timeline:

V1 = Multicam
A1 = Multicam production audio
A2 = Directly inserted boom recording
A3 = Music
A4 = Sound effects

The converter must preserve these as distinct
source types and relationships.

Do not force all audio into multicam containers.

Do not require source-level audio synchronization
for directly placed audio that has no such
relationship in the source project.

Do not transform ordinary nested sequences into
multicam sources unless their native behavior
indicates that they are multicam sources.


==================================================
34. WHY A FLATTENED MULTICAM IS NOT EQUIVALENT
==================================================

A flattened timeline can reproduce the selected
video footage and audible audio at the time of
conversion.

However, flattening can remove the user's ability
to:

- Switch camera angles.
- Inspect synchronized source angles.
- Select alternative microphones.
- Change the reference audio.
- Adjust the original multicam source.
- Access unused source coverage.
- Continue native multicam editing.

Therefore, a flattened result is not equivalent
to a native multicam conversion.

Similarly, a stack of synchronized clips is not
automatically a native multicam.

A stack may serve as:

- A diagnostic representation
- A synchronization reference
- An optional interchange format
- An explicitly requested fallback

It must not silently replace the primary native
multicam output.


==================================================
35. REQUIRED VALIDATION FIXTURES
==================================================

Create small native projects in both applications
that isolate each relevant audio relationship.

FIXTURE 1:
ONE CAMERA WITH EMBEDDED STEREO AUDIO

Validate source identity and ordinary audio mapping.

FIXTURE 2:
ONE CAMERA WITH AN EXTERNAL MONO WAV

Validate synchronization and source association.

FIXTURE 3:
ONE CAMERA WITH A MULTICHANNEL WAV

Validate independent physical channel mapping.

FIXTURE 4:
ONE CAMERA WITH EXTERNAL AUDIO AND RETAINED
EMBEDDED CAMERA AUDIO

Validate combined source-channel numbering.

FIXTURE 5:
THREE CAMERAS WITH ONE FIXED EXTERNAL RECORDING

Validate reference audio and video-only switching.

FIXTURE 6:
THREE CAMERAS WITH INDEPENDENT CAMERA AUDIO

Validate audio follows video.

FIXTURE 7:
THREE CAMERAS WITH SEPARATE AUDIO-ONLY ANGLE

Validate angle selection independently from
physical source-channel selection.

FIXTURE 8:
MULTICAM WITH MULTIPLE EXTERNAL RECORDINGS

Validate different audio sources and offsets.

FIXTURE 9:
MULTICAM WITH NAMED POLYWAV CHANNELS

Validate native microphone-name accessibility.

FIXTURE 10:
MULTICAM WITH PER-INSTANCE CHANNEL CHANGES

Use one audio recording repeatedly.

Change selected channels between editorial
instances while retaining source identity.

FIXTURE 11:
MULTICAM WITH LEFT/RIGHT CHANNEL CHANGES

Use multiple named microphone identities and
independently selectable left/right channels.

Validate that changing the channel does not
unintentionally change the microphone identity,
camera angle or output panning.

FIXTURE 12:
MULTICAM WITH NONZERO SOURCE AUDIO OFFSET

Validate precise source-time calculations.

FIXTURE 13:
MULTICAM WITH GAPS AND CAMERA RESTARTS

Validate discontinuous media coverage.

FIXTURE 14:
MULTICAM WITH MIXED AUDIO MODES

Include fixed production audio, direct WAV audio
and camera scratch audio within one project.

FIXTURE 15:
MULTICAM WITH PROCESSED AUDIO OUTPUTS

Validate effects, submixes, routing and processing
scope.

FIXTURE 16:
OFFLINE MEDIA FOLLOWED BY RELINKING

Validate that native source-channel metadata and
correct playback remain available after relinking.

FIXTURE 17:
LARGE PRODUCTION MULTICAM

Include approximately 11 video angles and a
multichannel production recording.

Include several minutes of continuous coverage,
multiple editorial edits and channel selections.

This ensures the converter does not merely work
on artificially short or simplified examples.


==================================================
36. NATIVE DIFFERENTIAL INSPECTION
==================================================

To establish the actual reader and writer
requirements, generate native project variations
in both applications.

Change exactly one property between each pair
of fixtures.

Example:

Resolve fixture A:
    Source channel 3 selected.

Resolve fixture B:
    Source channel 4 selected.

All other properties unchanged.

Compare the native project structures.

Determine which serialized relationships changed.

Additional controlled comparisons:

- Source audio unsynchronized vs. synchronized.
- Replace embedded audio vs. retain embedded audio.
- Ordinary timeline vs. native multicam.
- Source Audio Channels vs. Adaptive Tracks.
- Source Audio Channels vs. Reference Audio.
- Fixed audio vs. switched audio.
- Audio angle 1 vs. audio angle 2.
- Physical channel 1 vs. physical channel 2.
- Mono vs. stereo interpretation.
- Source-level mapping vs. instance-level mapping.
- Named metadata vs. generic metadata.
- Offline media vs. relinked media.
- Muted track vs. enabled track.
- Camera switch with unchanged audio.
- Audio channel switch with unchanged camera.
- Directly placed media vs. synchronized source.
- One sequence output vs. multiple sequence outputs.

Inspect:

- Object creation and removal.
- Reference relationships.
- Native object types.
- Identifier dependencies.
- Channel mapping structures.
- Audio source references.
- Timing and offset representations.
- Metadata propagation.
- Container configuration.
- Instance-specific audio selection.
- Project-level routing.

This is how the native writer should establish
the correct serialization behavior.

Do not guess proprietary field meanings based
only on their names.

Do not assume that copying a native object without
reconstructing its dependencies will create a
functional project.


==================================================
37. ACCEPTANCE CRITERIA
==================================================

A converted project is not successful merely
because it opens without an error.

A complete audio/multicam conversion must satisfy
the following applicable requirements:

1. The target application opens the project.

2. Original media can be relinked normally.

3. Source media identity remains consistent.

4. Intended multicam containers are native objects.

5. All intended camera angles are available.

6. Camera coverage and synchronization are preserved.

7. External production audio is audible.

8. Audio timing matches the source project.

9. Individual microphone channels remain accessible.

10. Actual physical source-channel selections are
    preserved.

11. Editorially meaningful channel names remain
    available when supported by the source media
    and native target application.

12. Audio angles and audio channels remain
    independent where intended.

13. Changing video angles does not change audio
    unless the original configuration requires it.

14. Changing a microphone does not unintentionally
    change the video angle.

15. Changing one editorial audio instance does not
    unintentionally modify every instance.

16. Mono and stereo interpretations are preserved.

17. Left/right source-channel distinctions are
    preserved.

18. Output panning is preserved independently of
    physical channel selection.

19. Audio effects and processing remain native
    and editable where equivalent functionality
    exists.

20. Track muting and clip enable states are preserved.

21. Relevant source offsets remain precise.

22. Direct audio placements remain direct where
    appropriate.

23. Source multicams remain reusable.

24. Editorial timelines remain selectable.

25. The resulting project can be edited further
    without rebuilding its audio synchronization
    or multicam architecture.

26. Unsupported or approximate translations are
    identified explicitly rather than silently
    discarded or replaced.

27. Reopening and relinking the converted project
    does not destroy its audio configuration.

28. Repeated conversion does not introduce systematic
    channel reassignment or timing drift.


==================================================
38. OVERALL ENGINEERING PRINCIPLE
==================================================

Premiere and Resolve are different implementations
of many shared editorial concepts.

The application should translate these concepts:

- Media identity
- Source interpretation
- Physical audio channels
- Audio synchronization
- Multicam organization
- Angle selection
- Channel selection
- Audio routing
- Timeline instances
- Audio processing
- Editorial decisions

The application should not merely translate:

- File names
- Track numbers
- Clip names
- Displayed labels
- Visible timeline layouts

A visually correct timeline may contain an
incorrect audio graph.

A correctly named microphone may reference the
wrong physical channel.

A synchronized multicam may contain inaccessible
audio.

An online audio file may have no functional
editorial reference.

The objective is to recreate the original
editorial behavior through the target application's
native architecture.

The reader must understand the source application's
complete representation.

The writer must construct the destination
application's native equivalent.

The original audio media should remain the
original audio media.

The native multicam should remain a native multicam.

The editor's choices should remain the editor's
choices.

The target user should not be required to manually
rebuild synchronization, recreate multicams,
reassign microphones, repair channel routing
or reconstruct the original editorial decisions
after conversion.


==================================================
39. DOCUMENTATION AND PRIMARY REFERENCE MATERIAL
==================================================

ADOBE PREMIERE PRO

Create Multi-Camera Source Sequences:

https://helpx.adobe.com/premiere/desktop/edit-projects/set-up-multi-camera-sequences-for-editing/create-a-multi-camera-source-sequence.html

Create and Edit Multi-Camera Target Sequences:

https://helpx.adobe.com/premiere/desktop/edit-projects/set-up-multi-camera-sequences-for-editing/create-and-edit-a-multi-camera-target-sequence.html

Audio Channel Mapping:

https://helpx.adobe.com/premiere/desktop/add-audio-effects/advanced-audio-techniques/audio-channel-mapping.html

Change Source Audio Channel Mapping:

https://helpx.adobe.com/premiere/desktop/add-audio-effects/advanced-audio-techniques/change-source-audio-channel-mapping.html

Assign Multiple Audio Channels:

https://helpx.adobe.com/premiere/desktop/add-audio-effects/advanced-audio-techniques/assign-multiple-audio-channels.html

Synchronize Audio and Video:

https://helpx.adobe.com/premiere/desktop/add-audio-effects/basic-audio-editing/synchronize-audio-and-video.html

Limitations of Merged Clips:

https://helpx.adobe.com/premiere/desktop/add-audio-effects/basic-audio-editing/limitations-of-merged-clips.html

Link Audio and Video Clips:

https://helpx.adobe.com/premiere/desktop/add-audio-effects/basic-audio-editing/link-audio-and-video-clips.html


BLACKMAGIC DESIGN DAVINCI RESOLVE

DaVinci Resolve 21.1 Reference Manual:

https://documents.blackmagicdesign.com/UserManuals/DaVinciResolveReferenceManual.pdf

Relevant chapters:

- Syncing Audio and Video
- Modifying Clips and Clip Attributes
- Multicam Editing
- Fairlight Audio Editing and Mixing

DaVinci Resolve 19.1 New Features Guide:

https://documents.blackmagicdesign.com/SupportNotes/DaVinci_Resolve_19_1_New_Features_Guide.pdf

Particularly important:

Page 16:
Native source audio channels in multicam editing.

Page 17:
Selecting alternative mono audio channels through
timeline context menus and the Inspector.

DaVinci Resolve 20 New Features Guide:

https://documents.blackmagicdesign.com/SupportNotes/DaVinci_Resolve_20_New_Features_Guide.pdf

Particularly important:

Page 56:
Reference audio source selection for multicam clips.

DaVinci Resolve 20 Fairlight Audio Guide:

https://documents.blackmagicdesign.com/UserManuals/DaVinci-Resolve-20-Fairlight-Audio-Post.pdf

Blackmagic Design Official Training:

https://www.blackmagicdesign.com/products/davinciresolve/training

Blackmagic Design Support and Documentation:

https://www.blackmagicdesign.com/support


ADDITIONAL SOURCE METADATA REFERENCES

European Broadcasting Union Broadcast Wave Format:

https://tech.ebu.ch/publications/tech3285

iXML Production Audio Metadata:

https://www.ixml.info/


IMPORTANT DOCUMENTATION LIMITATION

The official manuals establish user-facing
functionality and intended application behavior.

They do not necessarily document the complete
proprietary internal serialization of PRPROJ,
DRP or DRT files.

Use the manuals to determine what functionality
must be preserved.

Use controlled native project fixtures to determine
how the corresponding data must be read, represented
and written.

Do not confuse documented application behavior
with a verified native file-format specification.