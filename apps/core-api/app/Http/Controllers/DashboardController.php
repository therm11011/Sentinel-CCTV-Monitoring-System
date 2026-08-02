<?php

namespace App\Http\Controllers;

use Illuminate\Http\JsonResponse;

class DashboardController extends Controller
{
    public function index(): JsonResponse
    {
        return response()->json([
            'summary' => ['online' => 10, 'offline' => 2, 'recording' => 8, 'active_alerts' => 3],
            'cameras' => $this->cameraData(),
            'incidents' => $this->incidentData(),
        ]);
    }

    public function cameras(): JsonResponse
    {
        return response()->json(['data' => $this->cameraData()]);
    }

    public function incidents(): JsonResponse
    {
        return response()->json(['data' => $this->incidentData()]);
    }

    public function acknowledge(string $incident): JsonResponse
    {
        return response()->json(['data' => ['id' => $incident, 'status' => 'acknowledged']]);
    }

    private function cameraData(): array
    {
        $go2rtcBaseUrl = rtrim((string) env('GO2RTC_URL', 'http://127.0.0.1:1984'), '/');

        return [
            ['id' => 'cam-01', 'name' => 'Main Entrance', 'zone' => '1st Floor - Front Exterior', 'status' => 'online', 'recording' => true, 'stream_url' => "$go2rtcBaseUrl/api/stream.m3u8?src=cam01&mp4", 'player_url' => "$go2rtcBaseUrl/stream.html?src=cam01&mode=webrtc"],
            ['id' => 'cam-02', 'name' => 'Main Entrance(Movable)', 'zone' => '1st Floor - Front Exterior', 'status' => 'online', 'recording' => true, 'stream_url' => "$go2rtcBaseUrl/api/stream.m3u8?src=cam02&mp4", 'player_url' => "$go2rtcBaseUrl/stream.html?src=cam02&mode=webrtc"],
            ['id' => 'cam-03', 'name' => 'Second Floor', 'zone' => '2nd Floor', 'status' => 'online', 'recording' => true, 'stream_url' => "$go2rtcBaseUrl/api/stream.m3u8?src=cam03&mp4", 'player_url' => "$go2rtcBaseUrl/stream.html?src=cam03&mode=webrtc"],
            ['id' => 'cam-04', 'name' => 'Server Room', 'zone' => 'Building B', 'status' => 'offline', 'recording' => false, 'stream_url' => null],
        ];
    }

    private function incidentData(): array
    {
        return [
            ['id' => 'INC-1048', 'camera' => 'North Parking', 'type' => 'Motion after hours', 'severity' => 'high', 'status' => 'open', 'occurred_at' => now()->subMinutes(2)->toIso8601String()],
            ['id' => 'INC-1047', 'camera' => 'Loading Bay', 'type' => 'Camera obstruction', 'severity' => 'medium', 'status' => 'investigating', 'occurred_at' => now()->subMinutes(14)->toIso8601String()],
            ['id' => 'INC-1046', 'camera' => 'Main Entrance', 'type' => 'Person detected', 'severity' => 'low', 'status' => 'acknowledged', 'occurred_at' => now()->subMinutes(31)->toIso8601String()],
        ];
    }
}
