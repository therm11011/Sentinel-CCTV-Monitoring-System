<?php

use App\Http\Controllers\DashboardController;
use Illuminate\Support\Facades\Route;

Route::prefix('v1')->group(function () {
    Route::get('/health', fn () => ['status' => 'ok', 'service' => 'laravel-core']);
    Route::get('/dashboard', [DashboardController::class, 'index']);
    Route::get('/cameras', [DashboardController::class, 'cameras']);
    Route::get('/incidents', [DashboardController::class, 'incidents']);
    Route::patch('/incidents/{incident}/acknowledge', [DashboardController::class, 'acknowledge']);
});
